# UNTRACED free Kaggle GPU worker

This optional helper starts the authenticated ComfyUI scene-generation worker on a
Kaggle GPU runtime. It is designed for a free T4-class GPU session; it is not an
always-on production server.

## One-time Kaggle setup

1. Open `notebooks/UNTRACED_Kaggle_Free_GPU_Launcher.ipynb` from the
   `feat/gpu-aware-end-to-end-production` branch in Kaggle.
2. In Notebook options, select a GPU accelerator (T4 if available) and enable
   Internet.
3. In Kaggle Secrets, add `UNTRACED_COMFYUI_WORKER_TOKEN` using the same value
   configured in the deployed UNTRACED Cloudflare worker. Do not put the token
   in a notebook cell or print it.
4. Run the single bootstrap cell. It clones this feature branch, validates CUDA
   and free disk, downloads the anime checkpoint and IP-Adapter/CLIP Vision
   weights, installs ComfyUI/IPAdapter, creates the live-schema API workflow,
   authenticates to the queue, and starts the scene/character worker.

## Runtime behavior

- The model checkpoint is Animagine XL 4.0 Opt under CreativeML Open RAIL++-M.
  Review its license restrictions before commercial use. IP-Adapter and CLIP
  Vision weights are downloaded from the official h94/IP-Adapter repository
  under Apache-2.0.
- The bootstrap requires CUDA, at least 12 GiB VRAM and 15 GiB free in
  `/kaggle/working`; it fails closed when those preconditions are not met.
- ComfyUI binds only to `127.0.0.1:8188`. It does not create a public tunnel.
- The SDXL scene workflow and character asset workflow are separate. The
  character workflow has a concrete IP-Adapter weight and is validated against
  expected node IDs before the queue starts.
- Local character QC uses Qwen2.5-VL 3B in 4-bit mode. A QC failure remains a
  failure/manual-review state; no approval bypass is introduced.
- Runtime model weights and process state under `/kaggle/working` are temporary.
  The authenticated worker callback continues to store project checkpoints in
  the owner's private Drive. A disconnected Kaggle session is not a completed
  render and must be restarted before more GPU jobs can run.
- This helper does not prove that a generated image or character rig passed
  visual QC. Confirm live worker logs and the resulting project checkpoints.

No paid APIs, credits, R2 storage, public ComfyUI endpoint, or slideshow fallback
are used.
