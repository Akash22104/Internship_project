from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("chat", "0003_faceprofile"),
    ]

    operations = [
        migrations.AddField(
            model_name="message",
            name="evidence_score",
            field=models.FloatField(blank=True, null=True),
        ),
        migrations.AddField(
            model_name="message",
            name="evidence_label",
            field=models.CharField(default="unverified", max_length=20),
        ),
    ]
