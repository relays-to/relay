from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [
        ("msa", "0008_mark_soft_bounced_messages"),
    ]

    operations = [
        migrations.AddField(
            model_name="outgoingmessage",
            name="scheduled_at",
            field=models.DateTimeField(
                blank=True,
                help_text="Delivery time requested by the X-Send-After header. A past time sends the message immediately.",
                null=True,
                verbose_name="scheduled at",
            ),
        ),
    ]
