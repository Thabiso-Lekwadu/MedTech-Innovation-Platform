# Generated for the breakdown prediction tab.

from django.db import migrations


class Migration(migrations.Migration):

    dependencies = [
        ("portal", "0006_deployment_permission"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="access",
            options={
                "default_permissions": (),
                "managed": False,
                "permissions": [
                    ('approve_action', 'Approve, reject or review action requests (signed with the authenticator)'),
                    ('calibrate_twin', 'Recalibrate a twin from recorded readings'),
                    ('configure_deployment', "Set the deployment's reference place (the city this installation serves)"),
                    ('control_simulator', 'Start and stop the simulated feed and inject events'),
                    ('manage_appliances', 'Register, update, decommission and restore appliances'),
                    ('manage_consignments', 'Raise, append to, seal and confirm consignments'),
                    ('manage_ml_model', 'Retrain, roll back and monitor the breakdown prediction model'),
                    ('manage_users', 'Create users, assign roles, unlock and deactivate accounts'),
                    ('purge_appliances', "Permanently destroy an appliance's record"),
                    ('record_breakdown', "Log an appliance breakdown and its repair (the model's labels)"),
                    ('record_stock', 'Record stock going into and out of an appliance'),
                    ('request_action', 'Submit an action request or record a protective action taken'),
                    ('use_advisory', 'See guidance on what to do, and a plain-language explanation of the monitor'),
                    ('view_audit', 'Read and export the audit trail'),
                    ('view_breakdown', 'See predicted appliance breakdowns and ask the model for a prediction'),
                    ('view_dispatch', 'Evaluate trips and rank departure slots'),
                    ('view_monitor', "See the cold chain monitor, live readings and each appliance's record"),
                    ('view_simulation', 'Run interruption (power-cut) simulations'),
                    ('view_system', 'See which keys and settings the system has loaded, and test them'),
                    ('view_twin', 'See digital twin calibration and forecasts'),
                    ('view_validation', 'Run the validation suite and read forecast accuracy'),
                    ('view_weather', 'See weather, warnings and ambient exposure'),
                ],
            },
        ),
    ]
