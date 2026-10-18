from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("accounts", "0002_privacy_decisions"),
    ]

    operations = [
        migrations.AddField(
            model_name="profile",
            name="home_facility_id",
            field=models.CharField(blank=True, default="", max_length=64),
        ),
    ]
