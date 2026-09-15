
import modal

APP_NAME = "juggernaut-ragnarok-web"

UI_USER = "iqbal"
UI_PASSWORD = "Iqbal-RAG-9fK2mQ7vL4"

app = modal.App(APP_NAME)
model_volume = modal.Volume.from_name("juggernaut-models")


# ============================================================
# BUILD: NMKD UPSCALER
# ============================================================

def download_nmkd():
    from huggingface_hub import hf_hub_download

    hf_hub_download(
        repo_id="gemasai/4x_NMKD-Siax_200k",
        filename="4x_NMKD-Siax_200k.pth",
        local_dir="/opt/upscalers",
    )


# ============================================================
# GPU IMAGE
# ============================================================

gpu_image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install(
        "libgl1",
        "libglib2.0-0",
    )
    .pip_install(
        "torch==2.8.0",
        "torchvision==0.23.0",
        "diffusers==0.35.1",
        "transformers==4.56.0",
        "tokenizers==0.22.0",
        "huggingface-hub==0.36.0",
        "accelerate==1.10.1",
        "safetensors",
        "ultralytics==8.4.146",
        "spandrel==0.4.2",
        "Pillow",
        "numpy",
    )
    .run_function(download_nmkd)
)


# ============================================================
# WEB IMAGE
# ============================================================

web_image = (
    modal.Image.debian_slim(python_version="3.12")
    .pip_install(
        "gradio==5.49.1",
        "Pillow",
    )
)


# ============================================================
# GPU WORKER
# ============================================================

@app.cls(
    image=gpu_image,
    gpu="L4",
    cpu=4.0,
    memory=16384,
    volumes={"/models": model_volume},
    min_containers=0,
    max_containers=1,
    scaledown_window=60,
    timeout=1200,
    startup_timeout=900,
)
class Model:

    @modal.enter()
    def load(self):

        import hashlib
        import os
        import torch

        from ultralytics import YOLO
        from huggingface_hub import hf_hub_download

        from diffusers import (
            StableDiffusionXLPipeline,
            StableDiffusionXLImg2ImgPipeline,
            DPMSolverMultistepScheduler,
        )

        from spandrel import (
            ImageModelDescriptor,
            ModelLoader,
        )

        torch.backends.cuda.matmul.allow_tf32 = True
        torch.set_float32_matmul_precision("high")

        model_path = (
            "/models/juggernautXL_ragnarokBy.safetensors"
        )

        if not os.path.isfile(model_path):
            raise FileNotFoundError(
                f"Juggernaut checkpoint not found: {model_path}"
            )

        # ----------------------------------------
        # ADetailer detector paths
        # ----------------------------------------

        def detector_path(filename):

            permanent = f"/models/adetailer/{filename}"

            if os.path.isfile(permanent):
                return permanent

            return hf_hub_download(
                repo_id="Bingsu/adetailer",
                filename=filename,
                local_dir="/tmp/adetailer",
            )

        face_path = detector_path(
            "face_yolov9c.pt"
        )

        hand_path = detector_path(
            "hand_yolov9c.pt"
        )

        self.face_detector = YOLO(face_path)
        self.hand_detector = YOLO(hand_path)

        # ----------------------------------------
        # Juggernaut SDXL
        # ----------------------------------------

        print("Loading Juggernaut Ragnarok...")

        self.pipe = (
            StableDiffusionXLPipeline.from_single_file(
                model_path,
                config=(
                    "stabilityai/"
                    "stable-diffusion-xl-base-1.0"
                ),
                torch_dtype=torch.float16,
                use_safetensors=True,
            )
        )

        self.pipe = self.pipe.to("cuda")

        self.pipe.text_encoder.to(
            device="cuda",
            dtype=torch.float16,
        )

        self.pipe.text_encoder_2.to(
            device="cuda",
            dtype=torch.float16,
        )

        self.pipe.scheduler = (
            DPMSolverMultistepScheduler.from_config(
                self.pipe.scheduler.config,
                algorithm_type="sde-dpmsolver++",
                use_karras_sigmas=True,
            )
        )

        self.pipe.enable_vae_tiling()

        # Same components reused for detailer img2img
        self.img2img = (
            StableDiffusionXLImg2ImgPipeline(
                **self.pipe.components
            )
        )

        self.img2img.scheduler = (
            DPMSolverMultistepScheduler.from_config(
                self.img2img.scheduler.config,
                algorithm_type="sde-dpmsolver++",
                use_karras_sigmas=True,
            )
        )

        self.img2img.enable_vae_tiling()

        # ----------------------------------------
        # NMKD Siax upscaler
        # ----------------------------------------

        upscaler_path = (
            "/opt/upscalers/"
            "4x_NMKD-Siax_200k.pth"
        )

        expected_sha256 = (
            "560424d9f68625713fc47e9e7289a98a"
            "abe1d744e1cd6a9ae5a35e9957fd127e"
        )

        sha = hashlib.sha256()

        with open(upscaler_path, "rb") as f:
            while True:
                chunk = f.read(1024 * 1024)
                if not chunk:
                    break
                sha.update(chunk)

        actual = sha.hexdigest()

        if actual != expected_sha256:
            raise RuntimeError(
                "NMKD upscaler checksum failed."
            )

        self.upscaler = (
            ModelLoader().load_from_file(
                upscaler_path
            )
        )

        if not isinstance(
            self.upscaler,
            ImageModelDescriptor,
        ):
            raise RuntimeError(
                "NMKD file is not a supported "
                "image-to-image upscaler."
            )

        self.upscale_factor = int(
            self.upscaler.scale
        )

        print(
            "READY: Juggernaut + ADetailer + NMKD"
        )


    @modal.method()
    def ready(self):
        """Returns only after @modal.enter() has fully loaded the model."""
        return True


    # ========================================================
    # DETAILER HELPERS
    # ========================================================

    def expand_box(
        self,
        box,
        image_width,
        image_height,
        padding,
    ):

        x1, y1, x2, y2 = box

        w = x2 - x1
        h = y2 - y1

        x1 -= w * padding
        x2 += w * padding
        y1 -= h * padding
        y2 += h * padding

        return (
            max(0, int(x1)),
            max(0, int(y1)),
            min(image_width, int(x2)),
            min(image_height, int(y2)),
        )


    def feather_paste(
        self,
        base,
        enhanced,
        box,
    ):

        from PIL import (
            Image,
            ImageDraw,
            ImageFilter,
        )

        x1, y1, x2, y2 = box

        width = x2 - x1
        height = y2 - y1

        enhanced = enhanced.resize(
            (width, height),
            Image.Resampling.LANCZOS,
        )

        edge = max(
            6,
            min(
                24,
                width // 8,
                height // 8,
            ),
        )

        mask = Image.new(
            "L",
            (width, height),
            0,
        )

        draw = ImageDraw.Draw(mask)

        draw.rectangle(
            (
                edge,
                edge,
                max(edge, width - edge - 1),
                max(edge, height - edge - 1),
            ),
            fill=255,
        )

        mask = mask.filter(
            ImageFilter.GaussianBlur(
                edge / 2
            )
        )

        base.paste(
            enhanced,
            (x1, y1),
            mask,
        )

        return base


    def detail_regions(
        self,
        image,
        detector,
        prompt,
        negative_prompt,
        confidence,
        strength,
        steps,
        cfg,
        seed,
        padding,
        max_regions,
    ):

        import torch
        from PIL import Image

        prediction = detector.predict(
            source=image,
            conf=float(confidence),
            device="cpu",
            verbose=False,
        )[0]

        if prediction.boxes is None:
            return image

        boxes = (
            prediction.boxes.xyxy
            .cpu()
            .tolist()
        )

        if not boxes:
            return image

        boxes = sorted(
            boxes,
            key=lambda b:
                (b[2] - b[0])
                * (b[3] - b[1]),
            reverse=True,
        )[:int(max_regions)]

        result = image.copy()

        for index, raw_box in enumerate(boxes):

            box = self.expand_box(
                raw_box,
                result.width,
                result.height,
                padding,
            )

            x1, y1, x2, y2 = box

            crop = result.crop(box)

            if (
                crop.width < 32
                or crop.height < 32
            ):
                continue

            scale = (
                640
                / max(
                    crop.width,
                    crop.height,
                )
            )

            target_w = int(
                round(
                    crop.width
                    * scale
                    / 64
                )
                * 64
            )

            target_h = int(
                round(
                    crop.height
                    * scale
                    / 64
                )
                * 64
            )

            target_w = min(
                768,
                max(256, target_w),
            )

            target_h = min(
                768,
                max(256, target_h),
            )

            init_image = crop.resize(
                (target_w, target_h),
                Image.Resampling.LANCZOS,
            )

            generator = torch.Generator(
                device="cuda"
            ).manual_seed(
                int(seed)
                + index
                + 10000
            )

            enhanced = self.img2img(
                prompt=prompt,
                negative_prompt=(
                    negative_prompt or ""
                ),
                image=init_image,
                strength=float(strength),
                num_inference_steps=int(steps),
                guidance_scale=float(cfg),
                generator=generator,
            ).images[0]

            result = self.feather_paste(
                result,
                enhanced,
                box,
            )

        return result


    # ========================================================
    # NMKD CUSTOM UPSCALE
    # ========================================================

    def nmkd_upscale(self, image, target_scale):

        import gc
        import numpy as np
        import torch

        from PIL import Image

        target_scale = float(target_scale)

        if target_scale <= 1.0:
            return image

        if target_scale > 4.0:
            raise ValueError(
                "Upscale must be between 1.0x and 4.0x."
            )

        self.upscaler.cuda().eval()

        model_scale = self.upscale_factor

        tile_size = 192
        padding = 16

        width, height = image.size

        full_4x = Image.new(
            "RGB",
            (
                width * model_scale,
                height * model_scale,
            ),
        )

        try:

            with torch.inference_mode():

                for y in range(
                    0,
                    height,
                    tile_size,
                ):

                    for x in range(
                        0,
                        width,
                        tile_size,
                    ):

                        core_x2 = min(
                            x + tile_size,
                            width,
                        )

                        core_y2 = min(
                            y + tile_size,
                            height,
                        )

                        x0 = max(
                            0,
                            x - padding,
                        )

                        y0 = max(
                            0,
                            y - padding,
                        )

                        x1 = min(
                            width,
                            core_x2 + padding,
                        )

                        y1 = min(
                            height,
                            core_y2 + padding,
                        )

                        patch = image.crop(
                            (x0, y0, x1, y1)
                        ).convert("RGB")

                        array = (
                            np.asarray(patch)
                            .astype(np.float32)
                            / 255.0
                        )

                        tensor = (
                            torch.from_numpy(array)
                            .permute(2, 0, 1)
                            .unsqueeze(0)
                            .to("cuda")
                        )

                        prediction = (
                            self.upscaler(tensor)
                            .clamp(0, 1)[0]
                        )

                        prediction = (
                            prediction
                            .permute(1, 2, 0)
                            .float()
                            .cpu()
                            .numpy()
                        )

                        pred_image = (
                            Image.fromarray(
                                np.clip(
                                    np.rint(
                                        prediction * 255.0
                                    ),
                                    0,
                                    255,
                                ).astype(np.uint8)
                            )
                        )

                        left = (
                            x - x0
                        ) * model_scale

                        top = (
                            y - y0
                        ) * model_scale

                        right = (
                            left
                            + (core_x2 - x)
                            * model_scale
                        )

                        bottom = (
                            top
                            + (core_y2 - y)
                            * model_scale
                        )

                        core = pred_image.crop(
                            (
                                left,
                                top,
                                right,
                                bottom,
                            )
                        )

                        full_4x.paste(
                            core,
                            (
                                x * model_scale,
                                y * model_scale,
                            ),
                        )

                        del (
                            patch,
                            array,
                            tensor,
                            prediction,
                            pred_image,
                            core,
                        )

        finally:

            self.upscaler.cpu()

            gc.collect()
            torch.cuda.empty_cache()

        final_width = max(
            1,
            int(round(width * target_scale)),
        )

        final_height = max(
            1,
            int(round(height * target_scale)),
        )

        if abs(target_scale - 4.0) < 0.0001:

            result = full_4x

        else:

            result = full_4x.resize(
                (
                    final_width,
                    final_height,
                ),
                Image.Resampling.LANCZOS,
            )

            del full_4x

        return result


    # ========================================================
    # GENERATE ONE IMAGE
    # ========================================================

    @modal.method()
    def generate_one(
        self,
        prompt,
        negative_prompt,
        mode,
        requested_width,
        requested_height,
        main_steps,
        cfg,
        upscale_factor,
        detail_steps,
        seed,
        face_detailer,
        face_prompt,
        face_confidence,
        hand_detailer,
        hand_prompt,
        hand_confidence,
        detail_strength,
    ):

        import gc
        import io
        import torch

        from PIL import Image

        requested_width = int(requested_width)
        requested_height = int(requested_height)

        main_steps = int(main_steps)
        detail_steps = int(detail_steps)

        cfg = float(cfg)
        upscale_factor = float(upscale_factor)

        # SDXL latent dimensions must be divisible by 8.
        # User's requested dimensions are restored afterwards.
        internal_width = (
            (requested_width + 7) // 8
        ) * 8

        internal_height = (
            (requested_height + 7) // 8
        ) * 8

        generator = torch.Generator(
            device="cuda"
        ).manual_seed(
            int(seed)
        )

        # ----------------------------------------
        # Base SDXL generation
        # ----------------------------------------

        image = self.pipe(
            prompt=prompt,
            negative_prompt=(
                negative_prompt or ""
            ),
            width=internal_width,
            height=internal_height,
            num_inference_steps=main_steps,
            guidance_scale=cfg,
            generator=generator,
        ).images[0]

        # ----------------------------------------
        # Face Detailer
        # ----------------------------------------

        if face_detailer:

            actual_face_prompt = (
                face_prompt.strip()
                if face_prompt.strip()
                else prompt
            )

            image = self.detail_regions(
                image=image,
                detector=self.face_detector,
                prompt=actual_face_prompt,
                negative_prompt=negative_prompt,
                confidence=face_confidence,
                strength=detail_strength,
                steps=detail_steps,
                cfg=cfg,
                seed=seed,
                padding=0.38,
                max_regions=3,
            )

        # ----------------------------------------
        # Hand Detailer
        # ----------------------------------------

        if hand_detailer:

            actual_hand_prompt = (
                hand_prompt.strip()
                if hand_prompt.strip()
                else (
                    "realistic human hands, "
                    "five natural fingers, "
                    "correct hand anatomy, "
                    "natural skin texture"
                )
            )

            image = self.detail_regions(
                image=image,
                detector=self.hand_detector,
                prompt=actual_hand_prompt,
                negative_prompt=negative_prompt,
                confidence=hand_confidence,
                strength=detail_strength,
                steps=detail_steps,
                cfg=cfg,
                seed=int(seed) + 50000,
                padding=0.45,
                max_regions=4,
            )

        # ----------------------------------------
        # Restore exact requested resolution
        # ----------------------------------------

        if image.size != (
            requested_width,
            requested_height,
        ):

            image = image.resize(
                (
                    requested_width,
                    requested_height,
                ),
                Image.Resampling.LANCZOS,
            )

        # ----------------------------------------
        # User-selected upscale
        # ----------------------------------------

        if upscale_factor > 1.0:

            image = self.nmkd_upscale(
                image,
                upscale_factor,
            )

        # ----------------------------------------
        # PNG only in memory
        # ----------------------------------------

        buffer = io.BytesIO()

        image.save(
            buffer,
            format="PNG",
            compress_level=1,
        )

        final_width, final_height = image.size

        del image

        gc.collect()
        torch.cuda.empty_cache()

        return (
            buffer.getvalue(),
            int(seed),
            final_width,
            final_height,
            internal_width,
            internal_height,
        )



    # ========================================================
    # GENERATE ONE IMAGE WITH LIVE PROGRESS
    # ========================================================

    @modal.method()
    def generate_one_progress(
        self,
        prompt,
        negative_prompt,
        mode,
        requested_width,
        requested_height,
        main_steps,
        cfg,
        upscale_factor,
        detail_steps,
        seed,
        face_detailer,
        face_prompt,
        face_confidence,
        hand_detailer,
        hand_prompt,
        hand_confidence,
        detail_strength,
    ):

        import gc
        import io
        import queue
        import threading
        import torch

        from PIL import Image

        events = queue.Queue()

        requested_width = int(requested_width)
        requested_height = int(requested_height)

        main_steps = int(main_steps)
        detail_steps = int(detail_steps)

        cfg = float(cfg)
        upscale_factor = float(upscale_factor)

        internal_width = (
            (requested_width + 7) // 8
        ) * 8

        internal_height = (
            (requested_height + 7) // 8
        ) * 8


        def run_generation():

            try:

                events.put(
                    (
                        "progress",
                        1,
                        "Preparing GPU",
                        None,
                    )
                )

                generator = torch.Generator(
                    device="cuda"
                ).manual_seed(int(seed))


                # --------------------------------------------
                # Real SDXL denoising-step progress
                # --------------------------------------------

                def diffusion_callback(
                    pipeline,
                    step_index,
                    timestep,
                    callback_kwargs,
                ):

                    fraction = (
                        (step_index + 1)
                        / max(main_steps, 1)
                    )

                    percent = int(
                        2 + fraction * 78
                    )

                    percent = min(
                        percent,
                        80,
                    )

                    events.put(
                        (
                            "progress",
                            percent,
                            (
                                f"Diffusion "
                                f"{step_index + 1}/"
                                f"{main_steps}"
                            ),
                            None,
                        )
                    )

                    return callback_kwargs


                image = self.pipe(
                    prompt=prompt,
                    negative_prompt=(
                        negative_prompt or ""
                    ),
                    width=internal_width,
                    height=internal_height,
                    num_inference_steps=main_steps,
                    guidance_scale=cfg,
                    generator=generator,
                    callback_on_step_end=diffusion_callback,
                ).images[0]


                # --------------------------------------------
                # Face Detailer
                # --------------------------------------------

                if face_detailer:

                    events.put(
                        (
                            "progress",
                            82,
                            "Face Detailer",
                            None,
                        )
                    )

                    actual_face_prompt = (
                        face_prompt.strip()
                        if face_prompt.strip()
                        else prompt
                    )

                    image = self.detail_regions(
                        image=image,
                        detector=self.face_detector,
                        prompt=actual_face_prompt,
                        negative_prompt=negative_prompt,
                        confidence=face_confidence,
                        strength=detail_strength,
                        steps=detail_steps,
                        cfg=cfg,
                        seed=seed,
                        padding=0.38,
                        max_regions=3,
                    )

                    events.put(
                        (
                            "progress",
                            88,
                            "Face Detailer complete",
                            None,
                        )
                    )


                # --------------------------------------------
                # Hand Detailer
                # --------------------------------------------

                if hand_detailer:

                    events.put(
                        (
                            "progress",
                            89,
                            "Hand Detailer",
                            None,
                        )
                    )

                    actual_hand_prompt = (
                        hand_prompt.strip()
                        if hand_prompt.strip()
                        else (
                            "realistic human hands, "
                            "five natural fingers, "
                            "correct hand anatomy, "
                            "natural skin texture"
                        )
                    )

                    image = self.detail_regions(
                        image=image,
                        detector=self.hand_detector,
                        prompt=actual_hand_prompt,
                        negative_prompt=negative_prompt,
                        confidence=hand_confidence,
                        strength=detail_strength,
                        steps=detail_steps,
                        cfg=cfg,
                        seed=int(seed) + 50000,
                        padding=0.45,
                        max_regions=4,
                    )

                    events.put(
                        (
                            "progress",
                            94,
                            "Hand Detailer complete",
                            None,
                        )
                    )


                # --------------------------------------------
                # Exact requested base resolution
                # --------------------------------------------

                if image.size != (
                    requested_width,
                    requested_height,
                ):

                    image = image.resize(
                        (
                            requested_width,
                            requested_height,
                        ),
                        Image.Resampling.LANCZOS,
                    )


                # --------------------------------------------
                # Custom NMKD upscale
                # --------------------------------------------

                if upscale_factor > 1.0:

                    events.put(
                        (
                            "progress",
                            95,
                            (
                                f"Upscaling "
                                f"{upscale_factor:g}x"
                            ),
                            None,
                        )
                    )

                    image = self.nmkd_upscale(
                        image,
                        upscale_factor,
                    )

                    events.put(
                        (
                            "progress",
                            98,
                            "Upscale complete",
                            None,
                        )
                    )


                events.put(
                    (
                        "progress",
                        99,
                        "Preparing PNG",
                        None,
                    )
                )

                buffer = io.BytesIO()

                image.save(
                    buffer,
                    format="PNG",
                    compress_level=1,
                )

                final_width, final_height = image.size

                payload = (
                    buffer.getvalue(),
                    int(seed),
                    final_width,
                    final_height,
                    internal_width,
                    internal_height,
                )

                del image

                gc.collect()
                torch.cuda.empty_cache()

                events.put(
                    (
                        "done",
                        100,
                        "Complete",
                        payload,
                    )
                )

            except Exception as exc:

                events.put(
                    (
                        "error",
                        0,
                        str(exc),
                        None,
                    )
                )


        thread = threading.Thread(
            target=run_generation,
            daemon=True,
        )

        thread.start()


        while True:

            event = events.get()

            yield event

            if event[0] in (
                "done",
                "error",
            ):
                break



# ============================================================
# WEB UI
# ============================================================

@app.function(
    image=web_image,
    cpu=0.5,
    memory=1024,
    min_containers=0,
    max_containers=1,
    scaledown_window=120,
    timeout=3600,
)
@modal.asgi_app()
def web():

    import base64
    import io
    import random
    import secrets

    import gradio as gr

    from PIL import Image

    from fastapi import (
        FastAPI,
        Request,
    )

    from fastapi.responses import Response

    worker = Model()

    GPU_OPTIONS = {
        "L4 | 24 GB | $0.80/h": "L4",
        "A10 | 24 GB | $1.10/h": "A10",
        "L40S | 48 GB | $1.95/h": "L40S",
        "A100 40 GB | $2.10/h": "A100-40GB",
        "A100 80 GB | $2.50/h": "A100-80GB",
        "RTX PRO 6000 | 96 GB | $3.03/h": "RTX-PRO-6000",
        "H100 SXM5 | 80 GB | $3.95/h": "H100",
        "H200 SXM | 141 GB | $4.54/h": "H200",
        "B200 | 192 GB | $6.25/h": "B200",
        "T4 | 16 GB | $0.59/h | low VRAM": "T4",
    }


    # ========================================================
    # STREAM GENERATION
    # ========================================================

    def progress_html(
        current_image,
        total_images,
        percent,
        stage,
    ):

        percent = max(
            0,
            min(100, int(percent)),
        )

        overall = (
            (
                (current_image - 1)
                + percent / 100.0
            )
            / total_images
            * 100.0
        )

        return f"""
        <div style="font-size:16px;font-weight:600;
                    margin:8px 0 5px 0;">
            Image {current_image}/{total_images}
            — {percent}%
            &nbsp; • &nbsp; {stage}
        </div>

        <progress
            value="{percent}"
            max="100"
            style="width:100%;height:20px;">
        </progress>

        <div style="font-size:13px;margin-top:4px;">
            Overall: {overall:.0f}%
        </div>
        """


    def generate_stream(
        prompt,
        negative_prompt,
        mode,
        gpu_choice,
        width,
        height,
        main_steps,
        cfg,
        upscale_factor,
        detail_steps,
        seed,
        image_count,
        face_detailer,
        face_prompt,
        face_confidence,
        hand_detailer,
        hand_prompt,
        hand_confidence,
        detail_strength,
    ):

        if not prompt or not prompt.strip():
            raise gr.Error("Prompt লিখুন।")

        width = int(round(float(width)))
        height = int(round(float(height)))

        main_steps = int(
            round(float(main_steps))
        )

        detail_steps = int(
            round(float(detail_steps))
        )

        cfg = float(cfg)
        upscale_factor = float(upscale_factor)

        if (
            width < 256
            or width > 1536
            or height < 256
            or height > 1536
        ):
            raise gr.Error(
                "Width এবং Height 256–1536 দিন।"
            )

        if width * height > 1800000:
            raise gr.Error(
                "Base resolution 1.8 megapixels-এর "
                "মধ্যে রাখুন।"
            )

        if not 1 <= main_steps <= 100:
            raise gr.Error(
                "Main Steps 1–100 দিন।"
            )

        if not 1 <= detail_steps <= 50:
            raise gr.Error(
                "Detailer Steps 1–50 দিন।"
            )

        if not 1.0 <= cfg <= 15.0:
            raise gr.Error(
                "CFG 1.0–15.0 দিন।"
            )

        if not 1.0 <= upscale_factor <= 4.0:
            raise gr.Error(
                "Upscale 1.0x–4.0x দিন।"
            )

        count = int(image_count)

        base_seed = int(seed)

        if base_seed < 0:
            base_seed = random.randint(
                0,
                2_000_000_000,
            )

        if gpu_choice not in GPU_OPTIONS:
            raise gr.Error("Invalid GPU selection.")

        selected_gpu = GPU_OPTIONS[gpu_choice]

        # Each GPU type has its own independently scaling pool.
        SelectedModel = Model.with_options(
            gpu=selected_gpu,
            max_containers=1,
            scaledown_window=60,
        )

        selected_worker = SelectedModel()

        gallery_items = []
        seeds = []
        generation_info = ""

        # ----------------------------------------------------
        # GPU COLD-START KEEPALIVE
        # ----------------------------------------------------
        # @modal.enter() may take a while for a newly selected
        # GPU pool. Keep sending UI updates so mobile Gradio
        # does not sit silent while the GPU/model is starting.

        import queue as _queue
        import threading as _threading
        import time as _time

        _warmup_result = _queue.Queue()

        def _warm_gpu():
            try:
                selected_worker.ready.remote()
                _warmup_result.put(("ok", None))
            except BaseException as exc:
                _warmup_result.put(
                    ("error", f"{type(exc).__name__}: {exc}")
                )

        print(
            f"Selected GPU: {gpu_choice} -> {selected_gpu}"
        )

        _thread = _threading.Thread(
            target=_warm_gpu,
            daemon=False,
        )

        _thread.start()

        _started = _time.monotonic()

        # Immediate response to browser.
        yield (
            gallery_items,
            generation_info,
            progress_html(
                1,
                count,
                0,
                f"Starting {gpu_choice}",
            ),
        )

        while _thread.is_alive():

            elapsed = int(
                _time.monotonic() - _started
            )

            yield (
                gallery_items,
                generation_info,
                progress_html(
                    1,
                    count,
                    0,
                    f"Starting {gpu_choice} • {elapsed}s",
                ),
            )

            _time.sleep(2)

        _thread.join()

        status, message = _warmup_result.get()

        if status != "ok":
            raise gr.Error(
                f"{gpu_choice} failed to start: {message}"
            )

        yield (
            gallery_items,
            generation_info,
            progress_html(
                1,
                count,
                0,
                f"{gpu_choice} ready",
            ),
        )


        for index in range(count):

            image_number = index + 1
            current_seed = base_seed + index

            yield (
                gallery_items,
                generation_info,
                progress_html(
                    image_number,
                    count,
                    0,
                    "Starting",
                ),
            )


            for event in (
                selected_worker.generate_one_progress.remote_gen(
                    prompt,
                    negative_prompt,
                    mode,
                    width,
                    height,
                    main_steps,
                    cfg,
                    upscale_factor,
                    detail_steps,
                    current_seed,
                    bool(face_detailer),
                    face_prompt,
                    float(face_confidence),
                    bool(hand_detailer),
                    hand_prompt,
                    float(hand_confidence),
                    float(detail_strength),
                )
            ):

                kind = event[0]
                percent = event[1]
                stage = event[2]


                if kind == "progress":

                    yield (
                        gallery_items,
                        generation_info,
                        progress_html(
                            image_number,
                            count,
                            percent,
                            stage,
                        ),
                    )


                elif kind == "error":

                    raise gr.Error(
                        f"Generation failed: {stage}"
                    )


                elif kind == "done":

                    (
                        png_bytes,
                        used_seed,
                        out_width,
                        out_height,
                        internal_width,
                        internal_height,
                    ) = event[3]

                    image = Image.open(
                        io.BytesIO(png_bytes)
                    ).convert("RGB")

                    gallery_items.append(
                        (
                            image,
                            (
                                f"Seed: {used_seed} | "
                                f"{mode} | "
                                f"{out_width}x{out_height}"
                            ),
                        )
                    )

                    seeds.append(
                        str(used_seed)
                    )

                    generation_info = (
                        f"GPU: {gpu_choice} | "
                        f"Seeds: {', '.join(seeds)} | "
                        f"Base: {width}x{height} | "
                        f"Steps: {main_steps} | "
                        f"CFG: {cfg:g} | "
                        f"Upscale: {upscale_factor:g}x | "
                        f"Final: {out_width}x{out_height}"
                    )

                    yield (
                        gallery_items,
                        generation_info,
                        progress_html(
                            image_number,
                            count,
                            100,
                            "Complete",
                        ),
                    )


    # ========================================================
    # GRADIO UI
    # ========================================================

    PRESETS = {

        "Fast": {
            "width": 768,
            "height": 1024,
            "steps": 20,
            "cfg": 3.5,
            "upscale": 1.0,
            "detail_steps": 8,
        },

        "Highest Quality": {
            "width": 832,
            "height": 1216,
            "steps": 34,
            "cfg": 3.5,
            "upscale": 1.5,
            "detail_steps": 12,
        },
    }


    def apply_preset(selected_mode):

        preset = PRESETS[selected_mode]

        return (
            preset["width"],
            preset["height"],
            preset["steps"],
            preset["cfg"],
            preset["upscale"],
            preset["detail_steps"],
        )


    with gr.Blocks(
        title="Juggernaut XIII Ragnarok",
        delete_cache=(
            600,
            7200,
        ),
    ) as demo:

        gr.Markdown(
            "# Juggernaut XIII Ragnarok\n"
            "### Modal L4 • Custom Resolution • "
            "Custom Upscale • Progressive PNG"
        )

        mode = gr.Radio(
            choices=[
                "Fast",
                "Highest Quality",
            ],
            value="Fast",
            label="Generation Mode",
        )

        gpu_choice = gr.Dropdown(
            choices=list(GPU_OPTIONS.keys()),
            value="L4 | 24 GB | $0.80/h",
            label="GPU",
            interactive=True,
        )

        with gr.Row():

            width = gr.Number(
                value=768,
                precision=0,
                minimum=256,
                maximum=1536,
                label="Width",
            )

            height = gr.Number(
                value=1024,
                precision=0,
                minimum=256,
                maximum=1536,
                label="Height",
            )

        with gr.Row():

            main_steps = gr.Number(
                value=20,
                precision=0,
                minimum=1,
                maximum=100,
                label="Main Steps",
            )

            cfg = gr.Number(
                value=3.5,
                precision=2,
                minimum=1.0,
                maximum=15.0,
                label="CFG Scale",
            )

        with gr.Row():

            upscale_factor = gr.Number(
                value=1.0,
                precision=2,
                minimum=1.0,
                maximum=4.0,
                label="Upscale ×",
                info=(
                    "1.0 = off; e.g. "
                    "1.25, 1.4, 1.5, 2.0"
                ),
            )

            detail_steps = gr.Number(
                value=8,
                precision=0,
                minimum=1,
                maximum=50,
                label="Detailer Steps",
            )

        mode.change(
            fn=apply_preset,
            inputs=mode,
            outputs=[
                width,
                height,
                main_steps,
                cfg,
                upscale_factor,
                detail_steps,
            ],
            queue=False,
        )

        prompt = gr.Textbox(
            label="Prompt",
            lines=6,
            placeholder="Describe the image...",
        )

        negative_prompt = gr.Textbox(
            label="Negative Prompt",
            lines=3,
            value="",
        )

        with gr.Row():

            seed = gr.Number(
                value=-1,
                precision=0,
                label="Seed (-1 = Random)",
            )

            image_count = gr.Slider(
                minimum=1,
                maximum=4,
                value=2,
                step=1,
                label="Number of Images",
            )

        gr.Markdown("## Detailer")

        with gr.Row():

            face_detailer = gr.Checkbox(
                value=True,
                label="Face Detailer",
            )

            hand_detailer = gr.Checkbox(
                value=False,
                label="Hand Detailer",
            )

        face_prompt = gr.Textbox(
            label="Face Detail Prompt",
            lines=2,
            value=(
                "realistic youthful adult face, "
                "neutral natural skin tone, "
                "fine pores, subtle skin microtexture, "
                "realistic eyes, natural lips, "
                "minimal makeup, "
                "true-to-life photography"
            ),
        )

        hand_prompt = gr.Textbox(
            label="Hand Detail Prompt",
            lines=2,
            value=(
                "realistic human hands, "
                "five natural fingers, "
                "correct hand anatomy, "
                "natural skin texture"
            ),
        )

        with gr.Row():

            face_confidence = gr.Slider(
                0.10,
                0.90,
                value=0.30,
                step=0.05,
                label="Face Confidence",
            )

            hand_confidence = gr.Slider(
                0.10,
                0.90,
                value=0.30,
                step=0.05,
                label="Hand Confidence",
            )

        detail_strength = gr.Slider(
            0.10,
            0.50,
            value=0.20,
            step=0.05,
            label="Detailer Strength",
        )

        generate_button = gr.Button(
            "Generate",
            variant="primary",
        )

        progress_display = gr.HTML(
            value=""
        )

        gallery = gr.Gallery(
            label="Generated Images",
            columns=2,
            object_fit="contain",
            format="png",
        )

        generation_info = gr.Textbox(
            label="Used Seeds / Actual Settings"
        )

        generate_button.click(
            fn=generate_stream,
            inputs=[
                prompt,
                negative_prompt,
                mode,
                gpu_choice,
                width,
                height,
                main_steps,
                cfg,
                upscale_factor,
                detail_steps,
                seed,
                image_count,
                face_detailer,
                face_prompt,
                face_confidence,
                hand_detailer,
                hand_prompt,
                hand_confidence,
                detail_strength,
            ],
            outputs=[
                gallery,
                generation_info,
                progress_display,
            ],
            concurrency_limit=1,
            show_progress="minimal",
        )

        demo.queue(
            default_concurrency_limit=1
        )


    # ========================================================
    # HTTP BASIC AUTH
    # ========================================================

    fastapi_app = FastAPI()

    @fastapi_app.middleware("http")
    async def basic_auth(
        request: Request,
        call_next,
    ):

        header = request.headers.get(
            "authorization",
            "",
        )

        valid = False

        if header.startswith("Basic "):

            try:

                decoded = (
                    base64.b64decode(
                        header[6:]
                    )
                    .decode("utf-8")
                )

                username, password = (
                    decoded.split(":", 1)
                )

                valid = (
                    secrets.compare_digest(
                        username,
                        UI_USER,
                    )
                    and
                    secrets.compare_digest(
                        password,
                        UI_PASSWORD,
                    )
                )

            except Exception:
                valid = False

        if not valid:

            return Response(
                status_code=401,
                headers={
                    "WWW-Authenticate":
                    'Basic realm="Juggernaut Ragnarok"'
                },
            )

        return await call_next(request)

    return gr.mount_gradio_app(
        fastapi_app,
        demo,
        path="/",
        show_error=True,
    )
