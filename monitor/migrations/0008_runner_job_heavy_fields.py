from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("monitor", "0007_runner_job"),
    ]

    operations = [
        migrations.AddField(
            model_name="runnerjob",
            name="run_conclusion",
            field=models.CharField(blank=True, max_length=32),
        ),
        migrations.AddField(
            model_name="runnerjob",
            name="origin_run_id",
            field=models.BigIntegerField(blank=True, db_index=True, null=True),
        ),
    ]
