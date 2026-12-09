# Start UNTRACED ComfyUI on free Colab GPU

## Open from iPhone

1. Open the repository's `notebooks/UNTRACED_ComfyUI_Free_GPU_Launcher.ipynb` in GitHub.
2. Tap **Open in Colab** (or open Colab and use File → Open notebook → GitHub).
3. In Colab choose Runtime → Change runtime type → T4 GPU, if available.
4. Run the GPU check. If Google has not assigned a GPU, stop; do not continue on CPU for high-quality image generation.
5. Run the model setup cell. It downloads the official Animagine XL 4.0 Opt checkpoint (~6.94 GB) into `MyDrive/UNTRACED/models/`, validates the completed file size, and reuses it after a runtime restart. Review the CreativeML Open RAIL++-M license before commercial use. The later IP-Adapter setup cell downloads its Apache-2.0 adapter and matching CLIP Vision weights.
6. Run the remaining cells in order, approve the Google Drive mount, and open the authenticated ComfyUI URL printed by the notebook.
7. Build/import and test an SDXL workflow, then use ComfyUI **Save (API Format)**. Map real node IDs into the UNTRACED settings; do not copy example IDs from documentation.

## Important limitations

- Colab free GPU access is best-effort, temporary and may be unavailable or disconnected. It is not an always-on production host.
- The notebook exposes ComfyUI only through Colab's authenticated port proxy. This is safer than publishing an unauthenticated public ComfyUI endpoint.
- That browser proxy is not guaranteed to be reachable by GitHub Actions. Do not configure it as the production render-runner URL or put its session URL into GitHub secrets.
- Production automation needs a stable, authenticated GPU host reachable by the render runner. It can be self-hosted; it must not be an open public ComfyUI server.
- High-quality locked-character work needs reference conditioning (IP-Adapter or equivalent) and a separate local vision-language QC workflow. A basic text-to-image workflow does not guarantee character identity. Do not bypass QC.
- The anime checkpoint, IP-Adapter/CLIP Vision weights, generated images and logs under `MyDrive/UNTRACED/` persist in Drive; the running GPU process and in-memory ComfyUI queue do not persist after Colab disconnects.
- This is an operator-run free trial path, not proof that the current horror project is rendering. The 69 approved scene images remain untouched.

## Local workflow environment

Set `UNTRACED_IMAGE_FORGE_MODE=local_comfyui` only in a render-runner environment that can securely reach the ComfyUI API. Configure all variables documented in `LOCAL_HIGH_QUALITY_IMAGE_FORGE.md`, including the separate QC workflow. Do not set local mode until a live GPU generation and local QC pass have been verified.
