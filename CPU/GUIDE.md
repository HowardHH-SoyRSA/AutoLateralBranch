# BranchAngle CPU for Windows

Open **BranchAngle CPU.exe** in the extracted folder. On first use, allow setup to download the Python runtime and install the pinned packages. Keep the entire folder together in a short, writable path. After setup, analysis runs locally. Both recognition models are included.

## Your first measurement

1. Choose an upright, unmarked scan. Verify the scale in **Measure** and select a results folder.
2. Use **Arabidopsis** and **Visible junction** for the first run. Select **Measure** to process the scan.
3. In **Review**, select a branch. Press **F** to focus, **Space** to hide the overlay and **0** for the full image. Check every flagged row and scan for missed branches.
4. Save edits, then choose **Excel** to inspect the result table. Close the workbook before making new edits.

## Prepare the images

Use unmarked, full-resolution scans of separated branch segments. A plain matte black or white surface with strong contrast works best. Arrange the main stems so their upper ends point up and the lateral branches open upward. Keep cut ends, junctions and both inner edges in view. Use the same plane for a ruler and the specimens. Avoid shadow bands, overlapping plants, glare and perspective.

A true 10 mm diameter spans **236.22 px at 600 dpi** or **314.96 px at 800 dpi**. A file's print resolution can be unrelated to the specimen scale, especially after resizing or camera capture. Always verify it. Never infer the scale from a presumed stem width.

## Measure a batch

1. On **Measure**, drag in files or folders, or choose **Choose files…** or **Add folder…**. Enable **Include subfolders** first if needed. Standard TIFF, PNG, JPEG, BMP and WebP files are supported. Choose one scan per file.
2. Check the list. The folder importer skips common analysis directories, its own output runs, and some conventional annotation suffixes. **Select … to check** highlights exact byte duplicates and possible small graphics mixed among high-resolution scans. Inspect these entries before using **Remove**. It only changes the queue. Use **Files…** for any omitted original. Verify that no charts or drawings remain.
3. Select one or more rows and use **Rotate 90°** until the main stems point upward. Double-click an image name to view it in **Scale…**. Use **Sample…** to set a sample label for selected rows. The original filename stays in the workbook.
4. Select **Scale…** to check or override the physical scale. Click two well-separated ruler marks and set their real distance in millimeters. Alternatively, type the known pixels per millimeter. Press **Apply**. Apply to multiple scans only if they share the same scale. **Use image DPI** returns to the metadata. Confirm the displayed diameter after recalibration.
5. Choose the **Arabidopsis** model and **Visible junction** for the evaluated workflow. The folder icon selects another compatible local model. Use **Choose…** to set the results folder. Each run creates a new subfolder.
6. Select **Measure**. The CPU processes one image at a time. **Pause** finishes the current image before stopping. **Resume** continues the same batch. After reopening the app, use **Open results…** on its folder, then **… → Resume batch or retry failed scans**.

Leave **Auto orient** off for upright scans. For sideways or inverted scans with all specimens aligned, this option checks four quarter turns before measurement. A nonzero **Rotate 90°** selection takes precedence. Ambiguous scans keep their original orientation and receive a warning. Check the orientation in **Review** and the **Images** sheet. If necessary, set the turn manually and remeasure. Separate specimens that face different directions into individual calibrated images.

Leave **Filter gray debris** off for ordinary scans. The detector already rejects many isolated artifacts. On scans with small gray flecks or thin scratches, try this additional filter in a second run. It can change the apparent edge of pale tissue. Inspect both versions. The original RGB image remains visible. Non-neutral or mid-gray backgrounds may trigger automatic color normalization. Those results are flagged. Bright colors and phone images do not yet have independent accuracy estimates.

## What the angle means

The circle has **diameter 10 mm and radius 5 mm**. It sits between the two visible inner edges. The app extends a short arm along its terminal direction when necessary. The reported angle is the opening between the two exact tangents from the selected branching point to that circle. It is computed in degrees as **2 × arcsin(radius / distance from junction to center)**.

- **Visible junction** keeps the observed inner fork. It allows 0.07–0.12 mm between a supporting edge and the mathematical circle to account for the optical edge and the old drawing stroke. The circle radius stays fixed. The review flags a ray crossing tissue.
- **Edge contact** uses the same visible junction with zero optical margin, where that fit exists.
- **Clear tangents** allows the tangent intersection to move above an encroaching shoulder. It is a separate comparison convention. Check label consistency before combining batches.

**Wide openings require special care.** For openings near or above 90°, inspect both edges and compare the visible fork with the clear tangents. Use the same junction convention across a study.

These are measurements of the flattened, projected opening. They do not recover a three-dimensional growth angle. The software never uses genotype or recorded angles to decide a fit.

## Review before using the results

The **rose pointer** aims at the branch point. Thin lines lead to the two tangent contacts. **Blue dashes** show an extrapolated arm. The export restores the protected foreground pixels last, so some lines may look interrupted. **Amber** marks a result that needs checking. A bracket and question mark indicate a candidate without a defensible automatic angle.

- Start with **Fit** to find missed or duplicated forks. Branch IDs are local to each scan. The first IDs follow approximate rows and then left to right. Manually added branches receive new IDs. Historical numbers can differ.
- Choose **To check** or the filter icon above the list for extensions, crossings, unresolved angles, adjusted or excluded results. Select **All** to return. Use the scan selector or **Alt+Left / Alt+Right** to visit other images.
- **Next check** or **F8** advances through flagged rows across the batch. **Shift+F8** goes back. The count includes unresolved candidates. Save edits before changing scans. If prompted to save, navigate again once the save completes. Check for missed forks, empty scans and errors separately.
- Use the **Wide or shifted** filter for results at least 85° in the current or initial comparison fits, or when the first two conventions differ by at least 3°. This is a viewing aid. **Compare** or **V** opens the original automatic fits side by side. The wheel and pan affect both views. Press **J** to zoom to the fork, **F** for the full fit and **Space** to hide the lines. The arrows move among comparable results in the current filter. This view needs the original image and leaves your edits unchanged.
- Compare the visible inner fork, both edges, the cut tips and the circle against the original. A crossing can reflect curvature, hairs, a neighbor or a mismatched fit. **Accept** keeps the current geometry. **Exclude** keeps the audit record and removes the number from the result columns.
- **Junction** or **Center** moves the selected point with one click. Set the junction on the visible inner fork. Keep the center more than 5 mm away. Moving a center manually replaces the previous guide fit. Moving only the junction keeps existing guides. Use the editing **…** for numerical coordinates or the original alternative fits.
- **Extend arms** keeps the current junction. Select two points on the inner edge of one arm, first just before the cut and then at its end. Repeat for the other arm. Use a straight terminal region and separate the points by at least 0.6 mm. The fixed circle touches the two supporting lines. Blue dashes appear where the support continues beyond a cut. The angle is still measured from the chosen junction. If nearly parallel or curved supports make this unstable, set the center directly or exclude the candidate.
- Use **+** for a missing branch. Pick the junction and then the center. For an unresolved location, refine its junction or use **Extend arms**. The app never invents a numerical angle when contact fitting fails.
- Add a note for a difficult decision. Adjusted fits that still cross tissue need **Accept** before they become ready. **Undo**, **Redo** and **Restore** are available. Restore reinstates the original automatic row or removes an added one.
- Choose **Save edits** on each scan. The app creates a new annotated PNG and updates Excel. It keeps earlier images and automatic JSON records. A prompt to save leaves you on the current image while writing. Navigate again when saving finishes. A changed or missing original allows a read-only annotated preview when the PNG is available.

## Exported files

Open the **result folder containing batch.json** in the app. The workbook is an export. Edit measurements in Review, because a later export replaces spreadsheet changes. Store downstream calculations in a separate workbook.

- **Branch angles.xlsx → Angles** lists sample, filename, branch key, current angle, status, review reasons, notes and original alternatives. **Angle (°)** includes provisional numbers. **Ready (°)** includes unflagged, accepted and adjusted values. Resolve the Check rows before analysis. Using just the initial ready subset can bias a sample toward easier branches.
- **Images** lists scale, rotation, counts, paths, placement margins and source hashes. Check for failed files and unexpectedly empty scans. **Geometry** stores the junction, center, radius, tangent contacts, two extension lengths, crossings and fit diagnostics. Newly exported workbooks include manual guide points and imaging aids. **Protocol** records the method and model.
- Coordinates start at zero at the top-left pixel center of the oriented source. X points right and Y down. Add the left and top margins from Images for the annotated PNG. At an image edge, extra background may be added to hold the circle.
- **annotated** contains full-resolution, lossless PNGs. **previews** contains smaller JPEGs for convenience. Use the PNGs for inspection. **data** holds current records, **history** preserves first results and revisions. **status.json** records progress. Preserve the whole folder together.

## Train, pause and resume

Training is optional. To start, build a local training set from your own reviewed scans as described below.

1. On **Train**, use **Choose set…** or **From reviews…**. Choose **Train from scratch** or **Load model…** to start from existing BranchAngle weights. Set a model name and epoch count. **Advanced…** controls crop size, batch size and other training settings. Smaller batches can reduce memory requirements. Start a new run to change parameters.
2. Choose **Start training**. The chart tracks training loss. Development scores measure junction and circle detection. They are not angle errors. The best epoch is selected using only the development subset.
3. Choose **Pause training**. Wait for **Paused** before shutting down. This saves the current step, optimizer, losses, thread count and CPU random state, then exits the worker to release RAM. Closing the app during work also offers a safe pause.
4. Reopen the run from **Recent**, or **Train → Open training run…** and select the folder under **runs/training**. Choose **Resume training**. Keep the original run, configuration and training set intact at their original paths. After an abrupt shutdown, resume uses the most recent complete checkpoint. Work after that point may need to be repeated.
5. Choose **Use best model** when training finishes. Each run preserves **best.safetensors**, **final.safetensors**, **last.pt**, a configuration, status and history. Only the compatible .safetensors files are measurement models. Use **last.pt** only within its own run.

The default CPU training batch contains four 320 px crops. Training data are cached in memory. Training uses full precision. To continue from GPU training, start a new run with its exported model. Resume only CPU runs in this edition.

### Training on your own material

Create two separate measurement batches from different specimens, preferably different acquisition dates. Review all branches, including unflagged ones. Add missed forks and exclude incorrect detections. Resolve every Check row and save the edits. Automatic rows without warnings are included, so inspect the full scan. Choose **Train → From reviews…**, select the two result folders for fitting and development, then **Create set**.

Keep a third set with manual references for a genuine test, separate from all training and tuning. Training set creation checks for duplicate files. Keep the test set separate yourself. Renamed copies with changed encoding, crops, and different photographs of the same plant still require your attention. The program does not automatically learn from edits.

## Keyboard shortcuts

- **Ctrl+1 / 2 / 3** selects Measure, Review or Train. **Ctrl+O** adds files. **Ctrl+Shift+O** adds a folder. **Ctrl+Enter** starts measurement. **Ctrl+L** opens results. **F1** opens this guide.
- In Review, **Ctrl+G** goes to an Excel key or a local ID. **Up / Down** changes branches. **F8 / Shift+F8** navigates flagged rows. **V** compares junctions. **F** zooms to a branch, **0** fits the image, **Space** toggles the annotation.
- **J** sets a junction, **C** sets the center, **E** extends arms, **N** adds a branch and **Esc** cancels picking. **A** accepts, **X** excludes, **Ctrl+Z / Ctrl+Y** undoes or redoes, and **Ctrl+S** saves. Click the image or table after typing a note to use letter shortcuts.

## Troubleshooting

- **Scale needed** — use a physical ruler. The allowed manual range is 3–150 px/mm. Flat scans with matching horizontal and vertical DPI are preferred. Correct perspective or unequal pixel spacing before importing.
- **Few or no branches** — verify orientation, scale, contrast, file selection and model. Inspect the entire image for missed junctions. An image with zero detections is not evidence that no specimen is present.
- **Excel in use** — close the workbook and save again. The Review batch menu also offers **Rebuild Excel** from saved records.
- **Low memory** — close other programs and resume. For training, use fewer scans to reduce cache size or reduce the batch and crop size to reduce working memory.
- **File limits** — use one real page per image, at most 180 megapixels and at most 40 million normalized pixels. The first page of a scan with small thumbnails is supported. For oversized sheets, divide the originals into calibrated, nonduplicating sets of complete specimens.
- **Portability** — keep the entire application folder. Run it in a writable Windows directory. Old results keep their original source paths. If an original moved, you can inspect the saved PNG or measure the relocated scan in a new batch.

Use the bottom sidebar **…** to select light, dark or system appearance for the next launch. All inputs, settings, training data, models and exports remain local.
