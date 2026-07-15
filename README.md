# PhotoCull

A photo culling / auto-editing / organizing app for wildlife and bird
photography — built for Sony A6400 JPEG + ARW output, but works with any
camera's files.

## Get a real .dmg (recommended — no Terminal needed)

I can't compile a Mac binary myself (I'm running in a Linux environment,
no Mac available) — but GitHub gives free access to real Mac build
machines, and there's a workflow already set up in this folder
(`.github/workflows/build-dmg.yml`) that builds a proper `.dmg` on one.
Everything below happens in your web browser — no Terminal, no git
commands.

1. Go to https://github.com/new (make a free account first if needed:
   https://github.com/join)
2. Name the repository anything (e.g. `photocull`), leave everything
   else default, click **Create repository**
3. On the page that appears, click the link that says
   **"uploading an existing file"**
4. Open the unzipped `photocull` folder on your Mac, select **all**
   the files and folders inside it (⌘A), and drag them into the
   browser window
5. Scroll down, click the green **Commit changes** button
6. Click the **Actions** tab near the top of the repo page
7. If asked to enable Actions, click the green button to confirm
8. Click **"Build PhotoCull DMG"** in the left sidebar
9. Click the **"Run workflow"** dropdown button on the right → then the
   green **Run workflow** button inside it
10. Wait 5-10 minutes — refresh the page until you see a green
    checkmark (or red X) instead of a yellow dot
11. Click into the finished run, scroll down to **Artifacts**, and
    download **`PhotoCull-apple-silicon`** (if Apple menu → About This
    Mac says "Chip: Apple M...") or **`PhotoCull-intel`** (if it says
    "Processor: Intel...")
12. Unzip the downloaded file, open the `.dmg` inside, drag
    **PhotoCull.app** onto the **Applications** shortcut shown in the
    window

That app can now go straight in your Dock like any normal Mac app —
no Start.command, no Terminal, ever again.

**First launch:** right-click PhotoCull.app in Applications → **Open**
→ confirm. Normal one-time step for any app from outside the App Store.

**If step 10 shows a red X:** click into that run, click the failed
job, find the step with the X, and paste me what it says in that
step's log — I'll fix it directly, no need to debug it yourself.

## Simpler alternative: run it directly (no GitHub, no .dmg)

1. Unzip this folder somewhere permanent, like your Documents folder
2. Double-click **`Start.command`**
3. First time: a black Terminal window opens and sets things up
   automatically (few minutes, needs internet). Every time after:
   it just opens the app straight away.

**If macOS blocks it the first time** ("unidentified developer"):
right-click `Start.command` → **Open** → click **Open** again to confirm.

**If something goes wrong**, the Terminal window stays open and shows
the error in plain text instead of closing — copy everything it
printed and send it over.

## What it does

1. **Scan** — reads a folder of photos/RAW files (JPEG, HEIC, ARW, CR2,
   CR3, NEF, RAF, RW2, DNG, ORF), pulling date, GPS, camera and lens
   from EXIF
2. **Duplicate detection** — finds exact and near-duplicate burst
   frames, automatically keeps the best copy
3. **Blur/haze detection** — flags out-of-focus and flat/hazy shots for
   review before you commit to anything
4. **Auto-edit** — batch white balance, contrast, saturation, sharpening
   on the keepers, written to a new folder (originals untouched)
5. **Species ID** — tags photos with species names via iNaturalist's
   vision API (needs a free token, instructions are in the app's
   "Species ID" tab)
6. **Organize** — files keepers into folders by date, by location
   (from GPS), and by species

## Project layout

```
photocull/
├── .github/workflows/build-dmg.yml   ← builds the .dmg on GitHub
├── Start.command                       ← simpler alternative, no .dmg
├── main.py                             GUI app source
├── setup.py                            used by the .dmg build
├── core/
│   ├── scanner.py         folder scan + EXIF extraction
│   ├── dedupe.py            perceptual-hash duplicate detection
│   ├── blur_detector.py     sharpness + haze scoring
│   ├── auto_editor.py       batch auto-edit pipeline
│   ├── organizer.py         date/location/species foldering
│   └── species_id.py        iNaturalist species classifier
└── requirements.txt
```
