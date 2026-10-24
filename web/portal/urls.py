from django.urls import path

from . import views as v

app_name = "portal"
urlpatterns = [
    path("", v.home, name="home"),
    path("status/", v.status, name="status"),
    path("training/<slug:area_key>/", v.training, name="training"),
    path("help/", v.help_index, name="help"),
    path("help/forms/<str:name>.<str:ext>", v.help_form, name="help_form"),
    path("help/<slug:slug>/", v.help_doc, name="help_doc"),

    # 1. Cold Chain Monitor
    path("monitor/", v.monitor, name="monitor"),
    path("monitor/panel/", v.monitor_panel, name="monitor_panel"),
    path("monitor/feed/", v.feed, name="feed"),
    path("monitor/feed/action/", v.feed_action, name="feed_action"),
    path("monitor/stock/", v.stock, name="stock"),
    path("monitor/stock/<str:asset_id>/in/", v.stock_in, name="stock_in"),
    path("monitor/stock/<str:asset_id>/out/<str:batch_id>/", v.stock_out, name="stock_out"),
    path("monitor/facilities/", v.facility_options, name="facility_options"),
    path("monitor/register/", v.register, name="register"),
    path("monitor/register/save/", v.register_submit, name="register_submit"),
    path("monitor/rooms/", v.room_sensors, name="room_sensors"),
    path("monitor/rooms/save/", v.room_sensor_submit, name="room_sensor_submit"),
    path("monitor/decommission/", v.decommission, name="decommission"),
    path("monitor/decommission/<str:asset_id>/", v.decommission_submit, name="decommission_submit"),
    path("monitor/purge/<str:asset_id>/", v.purge_submit, name="purge_submit"),
    path("monitor/restore/<str:asset_id>/", v.restore_submit, name="restore_submit"),
    path("monitor/appliance/<str:asset_id>/", v.asset_page, name="asset"),

    # 2. Interruption Simulator
    path("simulation/", v.simulation, name="simulation"),
    path("simulation/cause/", v.cause_note, name="cause_note"),
    path("simulation/run/", v.simulation_run, name="simulation_run"),

    # 3. Digital Twins
    path("breakdown/", v.breakdown, name="breakdown"),
    path("breakdown/record/", v.breakdown_record, name="breakdown_record"),
    path("breakdown/predict/", v.breakdown_predict, name="breakdown_predict"),
    path("breakdown/model/", v.ml_model, name="ml_model"),
    path("breakdown/model/retrain/", v.ml_retrain, name="ml_retrain"),
    path("breakdown/model/<str:version>/promote/", v.ml_promote, name="ml_promote"),
    path("breakdown/repair/<int:breakdown_id>/", v.breakdown_restore, name="breakdown_restore"),
    path("breakdown/<str:asset_id>/", v.breakdown_detail, name="breakdown_detail"),
    path("twin/", v.twin, name="twin"),
    path("twin/<str:asset_id>/", v.twin_detail, name="twin_detail"),
    path("twin/<str:asset_id>/calibrate/", v.twin_calibrate, name="twin_calibrate"),

    # 4. Dispatch & Routing
    path("dispatch/", v.dispatch, name="dispatch"),
    path("dispatch/facilities/", v.facility_search, name="facility_search"),
    path("dispatch/setup/", v.setup, name="dispatch_setup"),
    path("dispatch/prefill/", v.plan_move, name="plan_move"),
    path("dispatch/prefill/clear/", v.clear_prefill, name="clear_prefill"),
    path("dispatch/evaluate/", v.evaluate, name="evaluate"),
    path("dispatch/map/trip/", v.trip_map, name="trip_map"),
    path("dispatch/conditions/", v.conditions, name="conditions"),
    path("dispatch/plan/", v.plan, name="plan"),
    path("dispatch/plan/all/", v.plan_all, name="plan_all"),
    path("dispatch/plan.csv", v.plan_csv, name="plan_csv"),
    path("dispatch/nearest/", v.nearest, name="nearest"),
    path("dispatch/custody/", v.custody, name="custody"),
    path("dispatch/custody/create/", v.custody_create, name="custody_create"),
    path("dispatch/custody/event/", v.custody_event, name="custody_event"),
    path("dispatch/custody/seal/", v.custody_seal, name="custody_seal"),
    path("dispatch/custody/confirm/", v.custody_confirm, name="custody_confirm"),
    path("dispatch/custody/verify/", v.custody_verify, name="custody_verify"),
    path("dispatch/custody/open/", v.custody_open, name="custody_open"),
    path("dispatch/custody/vehicle/", v.custody_vehicle, name="custody_vehicle"),
    path("dispatch/custody/clear/", v.custody_clear, name="custody_clear"),
    path("dispatch/certificate.<str:fmt>", v.certificate, name="certificate"),

    # 5. Weather & Ambient
    path("weather/", v.weather, name="weather"),
    path("weather/facility/", v.facility_weather, name="facility_weather"),
    path("weather/en-route/", v.en_route_weather, name="en_route_weather"),

    # 6. Guidance

    # 7. Validation
    path("validation/", v.validation, name="validation"),
    path("validation/run/", v.validation_run, name="validation_run"),
    path("validation/report.md", v.validation_markdown, name="validation_markdown"),
    path("validation/forecasts/", v.forecasts, name="forecasts"),
    path("validation/forecasts.csv", v.forecasts_csv, name="forecasts_csv"),

    # The two areas the console never had
    path("advisory/", v.advisory, name="advisory"),
    path("advisory/briefing.md", v.briefing_download, name="briefing_download"),
    path("actions/", v.actions, name="actions"),
    path("actions/new/", v.action_new, name="action_new"),
    path("actions/<str:ref>/", v.action_detail, name="action_detail"),
    path("actions/<str:ref>/print/", v.action_print, name="action_print"),
    path("system/", v.system, name="system"),
    path("system/reference/candidates/", v.reference_candidates, name="reference_candidates"),
    path("system/reference/set/", v.reference_set, name="reference_set"),
    path("data/", v.data, name="data"),
    path("data/export.csv", v.data_csv, name="data_csv"),
    path("audit/", v.audit, name="audit"),
    path("audit/export.csv", v.audit_export, name="audit_export"),
    path("manage/users/", v.users, name="users"),
    path("manage/users/<int:user_id>/", v.user_action, name="user_action"),
]
