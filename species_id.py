"""
species_id.py
Species-level tagging ("Asian Paradise Flycatcher") is the one piece of this
app that can't come from EXIF metadata - it requires an actual vision model
trained on species. This module defines a clean plugin interface so you can
wire in whichever backend you prefer, without touching the rest of the app.

Two ready-to-configure options are provided:

  1. iNaturalistClassifier - calls iNaturalist's computer-vision scoring
     endpoint (the same model that powers species suggestions on
     inaturalist.org). Free, no training required, strong global bird
     coverage. Confirmed details (verified against current docs/source
     as of this build):
       - Endpoint: POST https://api.inaturalist.org/v1/computervision/score_image
       - Auth: requires a JWT in the Authorization header (NOT a simple
         API key). Get yours by logging into inaturalist.org in a browser
         and visiting https://www.inaturalist.org/users/api_token — copy
         the token shown. It expires after 24 hours, so you'll paste in a
         fresh one each session (see README for the config file).
       - The reference image size used by iNat's own clients is a
         299x299 "squashed" (stretched, not cropped) JPEG.
       - Optional lat/lng/observed_on params improve accuracy by
         weighting toward species actually seen in that place/season —
         genuinely useful for you since GPS + date are already in EXIF.
       - Rate limit: iNat asks for max 60 requests/minute, under 10,000/day.
     One thing I could NOT verify from here (no route to api.inaturalist.org
     in my build environment): the exact field names in the JSON response.
     The parser below checks several likely key names and prints the raw
     response on a parse miss so you can adjust it in 30 seconds once you
     see a real response.

  2. LocalModelClassifier - loads a local PyTorch model file (.pt) you've
     trained yourself. Fastest + fully offline, but needs a labeled
     dataset first. Good next step once you've got a folder of your own
     tagged shots — I can help set up the training script then.
"""

import time
from abc import ABC, abstractmethod
from io import BytesIO
from typing import Optional

from PIL import Image

from .scanner import PhotoRecord


class SpeciesClassifier(ABC):
    @abstractmethod
    def identify(self, image_path: str, lat: Optional[float] = None,
                 lon: Optional[float] = None, observed_on: Optional[str] = None) -> Optional[str]:
        """Return a best-guess species common name, or None if unsure."""
        raise NotImplementedError


class iNaturalistClassifier(SpeciesClassifier):
    """
    Uses iNaturalist's computer vision scoring endpoint. See module
    docstring above for the auth setup you need to do once before this works.
    """
    ENDPOINT = "https://api.inaturalist.org/v1/computervision/score_image"
    MAX_REQUESTS_PER_MINUTE = 60

    def __init__(self, jwt_token: str, confidence_threshold: float = 0.4, debug: bool = False):
        if not jwt_token:
            raise ValueError(
                "iNaturalistClassifier needs a JWT token. Get one from "
                "https://www.inaturalist.org/users/api_token while logged in, "
                "then pass it here (see README)."
            )
        self.jwt_token = jwt_token
        self.confidence_threshold = confidence_threshold
        self.debug = debug
        self._last_request_time = 0.0
        self._min_interval = 60.0 / self.MAX_REQUESTS_PER_MINUTE

    def _throttle(self):
        elapsed = time.time() - self._last_request_time
        if elapsed < self._min_interval:
            time.sleep(self._min_interval - elapsed)
        self._last_request_time = time.time()

    def _prepare_image_bytes(self, image_path: str, record: Optional[PhotoRecord] = None) -> bytes:
        """Load + squash to 299x299 JPEG, matching iNat's own client behavior."""
        if record is not None and record.is_raw:
            import rawpy
            with rawpy.imread(record.path) as raw:
                thumb = raw.extract_thumb()
                if thumb.format.name == "JPEG":
                    img = Image.open(BytesIO(thumb.data))
                else:
                    img = Image.fromarray(raw.postprocess(half_size=True, use_camera_wb=True))
        else:
            img = Image.open(image_path)
        img = img.convert("RGB").resize((299, 299))  # squash, not crop — matches iNat clients
        buf = BytesIO()
        img.save(buf, "JPEG", quality=90)
        return buf.getvalue()

    def identify(self, image_path: str, lat: Optional[float] = None,
                 lon: Optional[float] = None, observed_on: Optional[str] = None) -> Optional[str]:
        return self._identify_with_record(image_path, None, lat, lon, observed_on)

    def identify_record(self, record: PhotoRecord) -> Optional[str]:
        lat, lon = record.gps if record.gps else (None, None)
        observed_on = record.capture_date.strftime("%Y-%m-%d") if record.capture_date else None
        return self._identify_with_record(record.path, record, lat, lon, observed_on)

    def _identify_with_record(self, image_path, record, lat, lon, observed_on) -> Optional[str]:
        try:
            import requests
        except ImportError:
            raise RuntimeError("pip install requests to use iNaturalistClassifier")

        try:
            image_bytes = self._prepare_image_bytes(image_path, record)
        except Exception as e:
            if self.debug:
                print(f"[species_id] failed to prepare image {image_path}: {e}")
            return None

        params = {}
        if lat is not None and lon is not None:
            params["lat"] = lat
            params["lng"] = lon
        if observed_on:
            params["observed_on"] = observed_on

        self._throttle()
        try:
            resp = requests.post(
                self.ENDPOINT,
                headers={"Authorization": self.jwt_token},
                files={"image": ("photo.jpg", image_bytes, "image/jpeg")},
                data=params,
                timeout=30,
            )
            resp.raise_for_status()
            data = resp.json()
        except Exception as e:
            if self.debug:
                print(f"[species_id] API call failed for {image_path}: {e}")
            return None

        return self._parse_response(data)

    def _parse_response(self, data: dict) -> Optional[str]:
        """
        Defensive parsing: iNat's response wraps results under a few
        possible keys depending on API version. If none of these match,
        dump the raw shape (in debug mode) so it can be fixed quickly.
        """
        results = data.get("results") or data.get("common_ancestor") and [data["common_ancestor"]] or []
        if not results:
            if self.debug:
                print(f"[species_id] no results in response, raw keys: {list(data.keys())}")
            return None

        top = results[0]
        score = (
            top.get("combined_score")
            or top.get("vision_score")
            or top.get("score")
            or 0
        )
        # scores are typically 0-100
        if isinstance(score, (int, float)) and score / 100.0 < self.confidence_threshold:
            return None

        taxon = top.get("taxon", top)
        name = (
            taxon.get("preferred_common_name")
            or taxon.get("common_name")
            or taxon.get("name")
        )
        if not name and self.debug:
            print(f"[species_id] couldn't find a name field, raw top result: {top}")
        return name


class LocalModelClassifier(SpeciesClassifier):
    """
    Loads a local image classification model (e.g. a fine-tuned ResNet/ViT
    saved as TorchScript) and a class-index -> species-name mapping.
    """

    def __init__(self, model_path: str, class_names: list[str], confidence_threshold: float = 0.5):
        import torch
        self.model = torch.jit.load(model_path)
        self.model.eval()
        self.class_names = class_names
        self.confidence_threshold = confidence_threshold

    def identify(self, image_path: str) -> Optional[str]:
        import torch
        from torchvision import transforms
        from PIL import Image

        preprocess = transforms.Compose([
            transforms.Resize(256),
            transforms.CenterCrop(224),
            transforms.ToTensor(),
            transforms.Normalize(mean=[0.485, 0.456, 0.406], std=[0.229, 0.224, 0.225]),
        ])
        img = Image.open(image_path).convert("RGB")
        tensor = preprocess(img).unsqueeze(0)

        with torch.no_grad():
            output = self.model(tensor)
            probs = torch.softmax(output, dim=1)[0]
            top_prob, top_idx = probs.max(dim=0)

        if top_prob.item() < self.confidence_threshold:
            return None
        return self.class_names[top_idx.item()]


def tag_species(records: list[PhotoRecord], classifier: SpeciesClassifier,
                 skip_duplicates=True, skip_blurry=True, progress_callback=None):
    """Mutates each record's .species field in place using the given classifier."""
    eligible = [r for r in records
                if not (skip_duplicates and r.is_duplicate_of) and not (skip_blurry and r.is_blurry)]
    total = len(eligible)
    for i, rec in enumerate(eligible):
        if hasattr(classifier, "identify_record"):
            # Richer path: passes GPS + date context (iNaturalistClassifier)
            rec.species = classifier.identify_record(rec)
        else:
            rec.species = classifier.identify(rec.path)
        if progress_callback:
            progress_callback(i + 1, total, rec.filename)
