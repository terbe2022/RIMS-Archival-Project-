# Run the Archives Accession Workbench on your own computer

The same app as the web demo, running only on your machine. Point it at any folder of yours. Files are read
where they are and nothing is uploaded. Only the files that need a model's judgment (images, scans, unclear
text) are sent to Lumen, and only if you pick a Lumen model setting. No GPU is needed.

## One-time setup

1. Install **Python 3.10 or newer** from https://www.python.org/downloads/ (Windows: tick "Add python.exe to PATH").
2. Download this repository: **Code → Download ZIP** on GitHub, then unzip it anywhere.
3. Optional, for model descriptions: create a key in your Lumen project (lumen.computes.illinois.edu → your
   project → API keys). Paste it as the only line of a new file `desktop/lumen.key`. That file never leaves
   your computer and is ignored by git.

## Start it

- **Windows:** double-click `desktop/Start Archives Workbench.bat`.
- **macOS / Linux:** run `desktop/start_archives_workbench.sh`.

The first start installs what it needs (a few minutes). Your browser then opens http://127.0.0.1:8911/app/.

## Use it

1. **Create a new intake.** Fill the form, or choose **Fill sample intake** to try a test collection.
2. Under **Files to assess**, choose **A folder on this computer** and paste the folder's path
   (Windows Explorer: Shift + right-click the folder → Copy as path).
3. Pick a **Model setting**:
   - `offline` calls no model at all.
   - `lumen_qwen4` is recommended for image collections (Qwen 4, the archivist's preferred describer in the ACC-PD-004 study).
4. **Submit intake and start**, watch the progress, review files, then **Export**.

Results are saved in `ArchivesWorkbench/runs` in your home folder.

## Good to know

- The app listens only on your own computer (127.0.0.1). Nobody else can reach it.
- Lumen may require the campus network or VPN.
- Sensitive collections: follow the archives' rules on what may be sent to Lumen. The `offline` setting keeps
  everything on your machine.
