import json
from pathlib import Path

from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils.text import slugify

from radar.models import GPU, REG, Affiliate, AIModel, Article, Config, Integration, Provider


def add(cls, name, **kw):
    return cls.objects.get_or_create(
        slug=slugify(name), defaults=dict(status="published", name=name, checked="2026-12-17", **kw)
    )[0]


class Command(BaseCommand):
    def add_arguments(self, parser):
        parser.add_argument(
            "--vast-only", action="store_true", help="Publish only Vast.ai on first launch"
        )

    @transaction.atomic
    def handle(self, **options):
        group, new = Group.objects.get_or_create(name="editor")
        if new:
            group.permissions.set(
                Permission.objects.filter(
                    content_type__app_label="radar",
                    content_type__model__in=["gpu", "offer", "aimodel", "article", "deal"],
                )
            )
        if Config.objects.exists():
            return
        Config.objects.create()
        terms = json.loads(
            (Path(__file__).resolve().parents[2] / "data" / "affiliate_terms_20261222.json").read_text(
                encoding="utf8"
            )
        )
        for _priority, name, url, role, program in REG:
            en = (
                role.replace("GPU и выделенные серверы", "GPU and dedicated servers")
                .replace("Облачные и выделенные GPU", "Cloud and dedicated GPUs")
                .replace("GPU-серверы", "GPU servers")
            )
            p = add(
                Provider,
                name,
                site=url,
                pricing="https://www.runpod.io/pricing" if name == "RunPod" else "",
                ru=role.replace("Marketplace GPU", "Маркетплейс GPU").replace(
                    "GPU Cloud", "Облачные GPU"
                ),
                en=en,
            )
            if options["vast_only"] and p.slug != "vastai":
                p.status = "disabled"
                p.save(update_fields=["status"])
            Integration.objects.create(provider=p)
            defaults = {"program": program} | terms.get(p.slug, {})
            if p.slug == "runpod":
                defaults.update(
                    customer_goal=25,
                    qualification="Каждый приглашённый потратил минимум 10 USD на RunPod.",
                )
            Affiliate.objects.create(provider=p, **defaults)
        for row in """RTX 4090|24|Ada
RTX 5090|32|Blackwell
H100|80|Hopper|SXM
A100|80|Ampere|PCIe
RTX 3090|24|Ampere
RTX 3060|12|Ampere
RTX 3060 8GB|8|Ampere
RTX A6000|48|Ampere|PCIe
RTX 6000 Ada|48|Ada|PCIe
RTX PRO 6000 Blackwell Workstation|96|Blackwell|PCIe
A100 40GB|40|Ampere|PCIe
H200|141|Hopper|SXM
B200|180|Blackwell|SXM
L4|24|Ada|PCIe
L40S|48|Ada|PCIe""".splitlines():
            name, size, family, *form = row.split("|")
            url = "https://www.nvidia.com/en-us/"
            if not form:
                url += "geforce/graphics-cards/compare/"
            elif form[0] == "SXM":
                url = "https://docs.nvidia.com/reference-architectures/hgx-ai-factory-h100-h200-b200/components"
            elif name.startswith("RTX"):
                url = "https://www.nvidia.com/content/dam/en-zz/Solutions/design-visualization/quadro-product-literature/NVIDIA-RTX-Blackwell-PRO-GPU-Architecture-v1.0.pdf"
            else:
                url += "data-center/" + name.split()[0].lower() + "/"
            add(
                GPU,
                name,
                family="NVIDIA " + family,
                form=form[0] if form else "Desktop PCIe",
                vram=size,
                source=url,
                ru="Инференс и обучение. Проверьте поддержку точности в движке."
                if int(size) >= 40
                else "Генерация изображений и локальные LLM. Сверьте объём памяти с контекстом.",
                en="Inference and training. Check precision support in your runtime."
                if int(size) >= 40
                else "Image generation and local LLMs. Check memory for your context window.",
            )
        for repo, n, license, arch, shape in zip(
            [
                "Qwen/Qwen2.5-7B-Instruct",
                "google/gemma-2-9b-it",
                "deepseek-ai/DeepSeek-R1-Distill-Qwen-7B",
                "meta-llama/Llama-3.1-8B-Instruct",
                "mistralai/Mistral-7B-Instruct-v0.3",
                "black-forest-labs/FLUX.1-schnell",
                "stabilityai/stable-diffusion-xl-base-1.0",
                "Wan-AI/Wan2.1-T2V-1.3B",
            ],
            [7.61, 9.24, 7.61, 8.03, 7.25, 12, None, 1.3],
            [
                "Apache-2.0",
                "Gemma",
                "MIT",
                "Llama 3.1",
                "Apache-2.0",
                "Apache-2.0",
                "OpenRAIL++",
                "Apache-2.0",
            ],
            ["Qwen2", "Gemma2", "Qwen2", "Llama", "Mistral", "Flow Transformer", "U-Net", "DiT"],
            [(28, 4, 128), (42, 8, 256), (28, 4, 128), (32, 8, 128), (32, 8, 128), None, None, None],
            strict=True,
        ):
            task = "llm" if shape else "video" if repo.startswith("Wan") else "image"
            name = repo.split("/")[1].replace(
                "stable-diffusion-xl-base-1.0", "Stable Diffusion XL Base 1.0"
            )
            add(
                AIModel,
                name,
                params=n,
                architecture=arch,
                license=license,
                source="https://huggingface.co/" + repo,
                task=task,
                engine="Transformers" if shape else "Diffusers",
                ru="Генерация текста. Проверьте формат весов, длину контекста и лицензию."
                if shape
                else "Учитывайте память кодировщика текста, VAE и разрешение при генерации.",
                en="Text generation. Verify weight format, context length and license."
                if shape
                else "Allow for the text encoder, VAE and generation resolution.",
                **dict(zip(["layers", "heads", "dimension"], shape or [], strict=False)),
            )
        for name, url, ru, en in [
            ("ComfyUI", "comfy.org", "Визуальные графы генерации", "Visual generation workflows"),
            ("Ollama", "ollama.com", "Локальный запуск моделей", "Local model runtime"),
            ("vLLM", "vllm.ai", "Сервер инференса", "Inference server"),
            ("llama.cpp", "github.com/ggml-org/llama.cpp", "Запуск GGUF", "GGUF runtime"),
            ("Open WebUI", "openwebui.com", "Веб-интерфейс чата", "Web chat interface"),
        ]:
            add(AIModel, name, task="tool", source="https://" + url, ru=ru, en=en)
        for row in r"""llm|Как выбрать GPU для LLM|Choosing a GPU for LLMs|Начните с карточки модели. Уточните общее число параметров и формат весов. Для MoE учитывайте даже неактивных экспертов.\nЗадайте максимальный контекст и число запросов в калькуляторе. Выберите карту с запасом и проверьте скорость на своём запросе.|Read the model card for total parameters and weight format. Include inactive MoE experts.\nSet maximum context and concurrency in the calculator. Leave headroom and benchmark a representative prompt.
memory|Как рассчитать VRAM|Estimating VRAM|Умножьте число параметров на битность и разделите на восемь. Для 7 млрд и 4 бит это 3,5 ГБ.\nДобавьте кеш ключей и значений, служебные данные формата и память движка. Для проверки измерьте пик на длинном ответе.|Multiply parameters by bits and divide by eight. At 7B and 4 bits this gives 3.5 GB.\nAdd KV cache, format overhead and runtime memory. Measure peak usage during a long response.
comfyui|Первый запуск ComfyUI|Getting started with ComfyUI|Выберите образ с совместимым драйвером. Открывайте интерфейс через защищённый туннель.\nЗагрузите проверенный граф и нужные веса. Начните с одного изображения, запишите пик VRAM и увеличивайте разрешение постепенно.|Choose an image with a compatible driver. Use a secure tunnel for access.\nLoad a trusted workflow and weights. Start with one image, record peak VRAM and increase resolution gradually.
spot|Spot или по запросу?|Spot or on-demand?|Spot могут прервать. Сохраняйте контрольные точки на независимый диск и проверьте перезапуск.\nДля интерактивного сервиса проверьте условия непрерывной аренды. При сравнении учитывайте стоимость повторной работы.|Spot workloads can be interrupted. Save checkpoints to independent storage and test restarts.\nFor interactive services check continuity terms. Include repeated work in the cost comparison.
storage|Что оплачивается после остановки?|What costs remain after shutdown?|Проверьте раздел дисков и снимков в панели провайдера. Остановка вычислений может сохранить платное хранилище.\nСкачайте результаты, проверьте копии и удалите ненужные тома. Сверьте остаточные начисления в биллинге.|Check disks and snapshots in the dashboard. Stopping compute may leave billable storage.\nDownload results, verify backups and remove unused volumes. Review remaining charges.
start|Как начать аренду|Renting your first GPU|На сайте провайдера проверьте регион, доступность, минимальное списание, стоимость диска и вывода данных.\nСравните итог в калькуляторе. Настройте лимит расходов, если он доступен. После короткого теста проверьте счёт и завершите ненужные ресурсы.|Check region, availability, minimum billing, disk and egress on the provider site.\nCompare totals in the calculator. Set a spending limit where available. After a short test, review billing and release unused resources.""".splitlines():
            slug, title, en, a, b = row.split("|")
            Article.objects.create(
                slug=slug,
                name=title,
                title_en=en,
                ru=a.replace(r"\n", "\n"),
                en=b.replace(r"\n", "\n"),
                status="published",
                faq=slug in ["storage", "spot"],
            )
