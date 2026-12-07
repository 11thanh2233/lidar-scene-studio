# P1?P2 LiDAR and RGB review

This directory contains the local P1?P2 launcher, rendering and validation code, and review configuration.

Keep the prepared nuScenes dataset and its scene index in the LiDAR-Scene-Studio project specified by `--project`. Supply the prepared camera donor bank with `--bank-dir`. Use the Python environment that has the project and camera dependencies installed.

```powershell
$cameraPython = "E:/BuildPhase/envs/camera-ai/Scripts/python.exe"
& $cameraPython p1_p2/p1p2.py --project E:/BuildPhase/LiDAR-Scene-Studio --bank-dir E:/BuildPhase/P2_Refined_Masks/bank --ai-python $cameraPython --port 8941
```

Open http://localhost:8941/#thu-nhanh. For the vehicle mesh review workflow, add `--cycles-blender <path-to-blender.exe>`. This workflow reads the checked-in asset manifest and needs the local GLB assets at the paths listed in it. Manual buffalo and cow insertion uses the GLB donors under `E:/BuildPhase/assets`. Asset files and their accompanying license files, nuScenes data, donor images and masks, Blender, and generated review outputs are local dependencies.

Run the synthetic integration check with `<camera-python> p1_p2/test_integration.py --project <LiDAR-Scene-Studio-project>`.
