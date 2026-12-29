# AutoLateralBranch

BranchAngle measures the opening between an Arabidopsis lateral branch and its main stem on a calibrated, flat scan. It detects forks, fits a 10 mm diameter circle between the inner edges and calculates the angle from the junction to the two tangent points. Use the desktop review tools to check fits, edit junctions and export a workbook with annotated images.

## Download for Windows x64

| Edition | Choose this edition for | Guide |
| --- | --- | --- |
| [CPU 1.1.0](https://github.com/HowardHH-SoyRSA/AutoLateralBranch/releases/download/windows-1/BranchAngle-Windows-CPU-1.1.0.zip) | A Windows PC without a dedicated GPU, or CPU-only analysis and training | [CPU guide](CPU/GUIDE.md) |
| [GPU 1.0.0](https://github.com/HowardHH-SoyRSA/AutoLateralBranch/releases/download/windows-1/BranchAngle-Windows-GPU-1.0.0.zip) | An NVIDIA GPU with a Windows driver compatible with CUDA 12.8 | [GPU guide](GPU/GUIDE.md) |

Both editions include the same two pretrained models. Start with **Arabidopsis** and **Visible junction**. The optional **Arabidopsis Wide** model uses a larger network. Keep the two editions in separate folders.

1. Extract one entire ZIP into a short, writable folder. Open **BranchAngle CPU.exe** or **BranchAngle GPU.exe**. The launchers are unsigned. [Release checksums](https://github.com/HowardHH-SoyRSA/AutoLateralBranch/releases/download/windows-1/SHA256SUMS.txt) are available for comparison.
2. Approve the first-time download of embedded Python and the required packages. This step uses python.org, PyPI and PyTorch. Allow 3 GB free for CPU setup or 15 GB for GPU setup. The GPU download includes a multi-gigabyte PyTorch wheel.
3. After installation the app works offline. It keeps the runtime, preferences and training jobs in its own folder. An existing Python installation and Microsoft Excel are optional.

The launchers use Windows .NET Framework 4.8. If setup stops, check **setup.log**, confirm internet access and free space, and retry. An interrupted setup can leave a folder starting with **.setup-**. Keep your **runs** and **training** folders when moving the installation.

## Measure and review

- **Measure** — Add an unmarked scan with separated branch segments. Orient stems upward. Check the pixels per millimeter against a ruler in the scan, especially after resizing or photographing specimens. Choose a results folder and start measurement.
- **Review** — Inspect the entire scan for missing or repeated detections. Press **F8** to go through warnings. Inspect extended arms, crossings and very wide openings carefully. Correct, accept or exclude each candidate and save.
- **Export** — Open the local workbook to see the measurements and geometry. The **Angle** column can contain provisional fits. **Ready** excludes pending checks and unresolved or excluded entries. Preserve the complete result folder for subsequent edits.

The quantity measured is the projected opening in the plane of the scan. It depends on the visible junction, scale and edge geometry. Use a consistent junction convention throughout a study. Validate the method on representative material before drawing biological conclusions.

## Train on your own data

Training is optional. Prepare two fully reviewed batches from different specimens, one for fitting and another for model selection. Select **Train → From reviews…** to make a local training set. Keep a third set separate for independent evaluation. The program does not train automatically when you save edits.

Use **Pause training** and wait for **Paused** before shutting down. Resume from the same edition and run folder. To switch devices, load the exported **.safetensors** model in the other edition and begin a new run. A training checkpoint belongs to its original run.

## Build from the source tree

On Windows, run **windows\build.cmd** from an extracted source tree or clone. It uses the .NET Framework x64 compiler to build both launchers. Open the executable inside the chosen edition folder. The two application directories are independent. Model files are stored as ordinary Git blobs.

For an unattended local check, run these PowerShell commands from the repository root after building. Substitute GPU for CPU in both places to test the other edition.

~~~powershell
$exe = (Resolve-Path '.\CPU\BranchAngle CPU.exe').Path
$setup = Start-Process -FilePath $exe -ArgumentList '--setup' -Wait -PassThru
if ($setup.ExitCode) { throw 'Check CPU\setup.log' }
$test = Start-Process -FilePath $exe -ArgumentList '--self-test' -Wait -PassThru
if ($test.ExitCode) { throw 'Check CPU\runs\desktop.log' }
Get-Content '.\CPU\runs\self-test.json'
~~~

The self-test opens all three pages offscreen and runs both models on a generated tensor. To analyze your own folder from PowerShell, adapt the two paths below.

~~~powershell
.\CPU\runtime\python.exe -B -X utf8 .\CPU\app\batch.py analyze 'C:\Scans' --output 'C:\Measurements'
~~~

Alternatively, install the chosen **requirements.txt** into a separate 64-bit Python 3.12 virtual environment and run **app\ui.py** with its interpreter. The requirements pin the Windows wheels by SHA-256. The two editions require different PyTorch builds.

To package both builds after compilation, run **python windows/package.py** with Python 3.12. It writes the two ZIPs and their checksums under **release**. Only explicitly listed application files, the compiled launchers and the two approved models enter each archive.

## Data and dependencies

This repository contains source code, installation scripts, user guides and trained model weights. It does not include specimen images, training arrays, workbooks, plots or research reports. Keep results, study folders and checkpoints local. Inspect staged changes before contributing.

The launcher downloads CPython, pip and packages including PyTorch, PySide6, OpenCV, NumPy, SciPy, Pillow, safetensors and openpyxl. See each installed distribution for its notices and license terms.
