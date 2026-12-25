from django.db import migrations


def guide(apps, schema_editor):
    apps.get_model("radar", "Article").objects.get_or_create(
        slug="runpod-start",
        defaults=dict(
            status="published", checked="2026-12-17",
            name="Первый запуск GPU на RunPod",
            title_en="Your first RunPod GPU",
            source="https://docs.runpod.io/pods/troubleshooting/zero-gpus",
            ru="""1. Откройте официальный сайт RunPod и раздел Pods. Подберите GPU по памяти. Сверьте итоговую ставку, тип аренды, регион и условия хранения на экране создания Pod.

2. Выберите доверенный шаблон с нужным окружением. Определите, где будут храниться веса и результаты. Если нужен перенос между машинами, проверьте доступность сетевого тома в выбранном регионе.

3. После запуска проверьте доступную память командой nvidia-smi и выполните короткий тест. Сохраните результаты вне временного диска.

4. При остановке Pod видеокарта освобождается. К моменту перезапуска её может занять другой пользователь. Если доступных GPU нет, проверьте варианты восстановления из документации ниже. Перед удалением проверьте резервные копии и отдельно проверьте расходы на тома.""",
            en="""1. Visit RunPod and open Pods. Select a GPU with sufficient memory. Check the total rate, rental type, region and storage terms on the deployment screen.

2. Choose a trusted template. Decide where to keep weights and outputs. If you need to move between machines, check network volume availability in your region.

3. After starting, use nvidia-smi to check available memory and run a short test. Save outputs outside temporary storage.

4. Stopping a Pod releases the GPU. Another user may rent it before you restart. If there are no GPUs available, check the recovery options in the linked documentation. Verify backups before deletion and check remaining volume charges.""",
        ),
    )
    apps.get_model("radar", "Provider").objects.filter(slug="runpod",pricing="").update(pricing="https://www.runpod.io/pricing")


class Migration(migrations.Migration):
    dependencies = [("radar", "0002_info_alter_affiliate_program_alter_affiliate_proof_and_more")]
    operations = [migrations.RunPython(guide, migrations.RunPython.noop)]
