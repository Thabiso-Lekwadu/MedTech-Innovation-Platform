"""Portal views, one module per tab, in the Streamlit console's tab order."""
from .admin import audit, audit_export, user_action, users  # noqa: F401
from .common import help_doc, help_form, help_index, home, status, training  # noqa: F401
from .dispatch import (  # noqa: F401
    certificate, clear_prefill, conditions, custody, custody_clear, custody_confirm, custody_create,
    custody_event, custody_open, custody_seal, custody_vehicle, custody_verify, dispatch, evaluate, facility_search, nearest, plan, plan_all, plan_csv, plan_move, setup, trip_map)
from .monitor import (  # noqa: F401
    asset_page, decommission, decommission_submit, facility_options, feed, feed_action, monitor,
    monitor_panel, purge_submit, register, register_submit, restore_submit, room_sensor_submit,
    room_sensors, stock, stock_in,
    stock_out)
from .simulation import cause_note, simulation, simulation_run  # noqa: F401
from .system import reference_candidates, reference_set, system  # noqa: F401
from .twins import twin, twin_calibrate, twin_detail  # noqa: F401
from .validation import forecasts, forecasts_csv, validation, validation_markdown, validation_run  # noqa: F401
from .weather import en_route_weather, facility_weather, weather  # noqa: F401
from .data import data, data_csv  # noqa: F401,E402
from .actions import action_detail, action_new, action_print, actions  # noqa: F401,E402
from .advisory import advisory, briefing_download  # noqa: F401,E402
from .breakdown import (  # noqa: F401,E402
    breakdown, breakdown_detail, breakdown_predict, breakdown_record, breakdown_restore,
    ml_model, ml_promote, ml_retrain,
)
