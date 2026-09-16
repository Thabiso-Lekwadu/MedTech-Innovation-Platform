"""What a probe can and cannot measure — and what that means for a verdict.

## Why this module exists

The system's central differentiator is that it detects **freezing**, which a
vaccine vial monitor cannot. Freezing destroys aluminium-adjuvanted vaccines
instantly and irreversibly, and a VVM's colour dot registers nothing.

That claim is only as good as the sensor underneath it. A DHT11 has an operating
range of **0 to 50 degC**. It cannot read a negative temperature — not
inaccurately, *at all*. A consignment that spent four hours at −3 degC produces a
DHT11 log that looks like a clean run, and every downstream layer of this system
would then certify a destroyed batch as usable.

Note the part that is easy to get wrong, because this codebase got it wrong for
several revisions: the **DHT22/AM2302 is NOT a 0–50 degC part.** Its datasheet
range is −40 to +80 degC at ±0.5 degC, so it does cover the freeze side. The
0–50 degC floor belongs to the DHT11, a visually similar and much cheaper part.
Conflating the two caused every DHT22-fed appliance to be wrongly marked
freeze-blind and downgraded to `review`. Ranges here are datasheet values and
are cited in `hardware/README.md`; do not edit them from memory.

So sensor capability is modelled explicitly, it travels with the reading, and the
verdict refuses to claim more than the instrument can support. `freeze_detection`
is `"covered"` or `"blind"`, never absent, and a blind sensor on a freeze-
sensitive product downgrades a disposition rather than silently passing it.

This is the difference between a system that is right and a system that is right
only when nothing interesting happens.

## The other half: resolution and accuracy

The 2–8 degC window is 6 degC wide. A probe with ±2 degC accuracy (DHT11) cannot
tell 7 degC from 9 degC, so it cannot police the upper bound either. Each sensor
therefore carries an `adequacy` judgement against the window it is being asked to
guard, and `assess_sensor` says plainly what it is fit for.

Specifications below are from manufacturer datasheets. `verified` marks whether
THIS installation has actually checked the device against a reference — which
none has, and the field says so rather than implying otherwise.
"""
from __future__ import annotations

from dataclasses import dataclass, field

# WHO PQS E006 requires cold-chain monitoring devices to be accurate to within
# ±0.5 degC over the 2–8 degC range. That is the bar a probe has to clear to be
# used for a disposition decision rather than for a trend line.
PQS_ACCURACY_REQUIREMENT_C = 0.5


@dataclass(frozen=True)
class SensorSpec:
    """One probe model's published capability."""

    key: str
    name: str
    min_c: float
    max_c: float
    accuracy_c: float                 # datasheet typical, over the part's rated band
    resolution_c: float
    interface: str = ""
    note: str = ""
    # True only when this installation has calibrated the device against a
    # reference thermometer. A datasheet is a promise, not a measurement.
    verified: bool = False

    @property
    def can_detect_freezing(self) -> bool:
        """Can it report a temperature below 0 degC at all?"""
        return self.min_c < 0.0

    @property
    def meets_pqs_accuracy(self) -> bool:
        return self.accuracy_c <= PQS_ACCURACY_REQUIREMENT_C

    def covers(self, low_c: float, high_c: float) -> bool:
        return self.min_c <= low_c and self.max_c >= high_c

    def as_dict(self) -> dict:
        return {
            "key": self.key, "name": self.name,
            "range_c": [self.min_c, self.max_c],
            "accuracy_c": self.accuracy_c, "resolution_c": self.resolution_c,
            "interface": self.interface,
            "can_detect_freezing": self.can_detect_freezing,
            "meets_pqs_accuracy": self.meets_pqs_accuracy,
            "calibration_verified_here": self.verified,
            "note": self.note,
        }


SENSORS: dict[str, SensorSpec] = {
    "dht11": SensorSpec(
        key="dht11", name="DHT11", min_c=0.0, max_c=50.0,
        accuracy_c=2.0, resolution_c=1.0, interface="1-wire proprietary",
        note="Cannot read below 0 degC, so it is blind to freezing. At ±2 degC "
             "over a 6 degC window it cannot police the upper bound either. Not "
             "usable for a pharmaceutical disposition under any framing."),
    "dht22": SensorSpec(
        key="dht22", name="DHT22 / AM2302", min_c=-40.0, max_c=80.0,
        accuracy_c=0.5, resolution_c=0.1, interface="1-wire proprietary",
        note="Range -40 to +80 degC per the AM2302 datasheet, so it DOES cover "
             "the freeze side -- unlike the DHT11 it is routinely confused "
             "with. It therefore CAN evidence a freeze excursion. Two caveats "
             "that hold it short of a disposition-grade instrument: +-0.5 degC "
             "exactly meets the PQS bar with no margin left for drift, and it "
             "is a polymer humidity sensor with a temperature side-channel "
             "rather than a metrology part, with no traceable calibration "
             "path. Good enough to develop, demonstrate and trend against; "
             "verify against a reference before it certifies a batch."),
    "tmp117": SensorSpec(
        key="tmp117", name="TI TMP117", min_c=-55.0, max_c=150.0,
        accuracy_c=0.1, resolution_c=0.0078, interface="I2C",
        note="±0.1 degC without calibration, NIST-traceable. Covers both sides "
             "of the window with margin. The right part for this application."),
    "sht4x": SensorSpec(
        key="sht4x", name="Sensirion SHT4x", min_c=-40.0, max_c=125.0,
        accuracy_c=0.2, resolution_c=0.01, interface="I2C",
        note="Temperature and humidity in one part, both sides of the window "
             "covered. A good second choice, and it keeps the humidity channel."),
    "ds18b20": SensorSpec(
        key="ds18b20", name="Maxim DS18B20", min_c=-55.0, max_c=125.0,
        accuracy_c=0.5, resolution_c=0.0625, interface="1-Wire",
        note="Covers freezing and just meets the PQS accuracy bar. Cheap and "
             "rugged, but no humidity channel."),
    "pt100": SensorSpec(
        key="pt100", name="PT100 RTD (class A)", min_c=-200.0, max_c=600.0,
        accuracy_c=0.15, resolution_c=0.01, interface="4-wire / transmitter",
        note="Laboratory-grade. Overkill for a clinic fridge, correct for a "
             "reference channel during a calibration exercise."),
    "simulated": SensorSpec(
        key="simulated", name="Simulated probe (no physical device)",
        min_c=-60.0, max_c=80.0, accuracy_c=0.0, resolution_c=0.001,
        interface="none",
        note="Not an instrument. Unbounded because it is arithmetic, not "
             "measurement — it must never be treated as evidence about a "
             "physical appliance."),
}

# Probe origins that describe a simulator rather than a physical instrument.
SIMULATED_ORIGINS = frozenset({"local_sim", "simulator", "wokwi", "wokwi_hardware"})

DEFAULT_SENSOR = "simulated"


def get_sensor(key: str | None) -> SensorSpec:
    """Look up a spec. An unknown sensor is UNKNOWN, never assumed adequate."""
    if not key:
        return SENSORS[DEFAULT_SENSOR]
    normalised = str(key).strip().lower().replace("-", "").replace(" ", "")
    if normalised in SENSORS:
        return SENSORS[normalised]
    for spec in SENSORS.values():
        if normalised in spec.name.lower().replace("-", "").replace(" ", ""):
            return spec
    return SensorSpec(
        key=normalised, name=f"Unknown sensor '{key}'",
        # Deliberately pessimistic: an unidentified probe gets no credit for
        # capabilities nobody has demonstrated.
        min_c=0.0, max_c=50.0, accuracy_c=2.0, resolution_c=1.0,
        note="This probe model is not in the capability registry, so nothing is "
             "known about its range or accuracy. It is treated as incapable of "
             "detecting freezing until identified — silence is not a capability.")


@dataclass
class SensorAssessment:
    """What this probe is fit to conclude about this product."""

    sensor: SensorSpec
    product_name: str
    freeze_sensitive: bool
    target_min_c: float
    target_max_c: float
    freeze_detection: str = "covered"      # "covered" | "blind" | "simulated"
    adequacy: str = "adequate"             # "adequate" | "limited" | "inadequate"
    findings: list[str] = field(default_factory=list)

    def as_dict(self) -> dict:
        return {
            "sensor": self.sensor.as_dict(),
            "product": self.product_name,
            "freeze_detection": self.freeze_detection,
            "adequacy": self.adequacy,
            "findings": self.findings,
            "headline": self.headline(),
        }

    def headline(self) -> str:
        if self.freeze_detection == "simulated":
            return ("Simulated feed — no physical instrument, so nothing here is "
                    "evidence about a real appliance.")
        if self.freeze_detection == "blind":
            return (f"{self.sensor.name} CANNOT detect freezing. A sub-zero "
                    f"excursion would not appear in this record at all.")
        if self.adequacy == "adequate":
            return f"{self.sensor.name} covers both sides of the {self.product_name} window."
        return f"{self.sensor.name} has limitations against the {self.product_name} window."


def assess_sensor(sensor_key: str | None, product, probe_origin: str | None = None
                  ) -> SensorAssessment:
    """Judge a probe against the product it is guarding.

    `product` is a `potency.ProductProfile`. The judgement is deliberately
    unforgiving: the cost of overstating a probe is a destroyed batch certified
    as usable, and the cost of understating one is a line of text.
    """
    spec = get_sensor(sensor_key)
    simulated = (probe_origin or "").lower() in SIMULATED_ORIGINS or spec.key == "simulated"

    assessment = SensorAssessment(
        sensor=spec, product_name=getattr(product, "name", "product"),
        freeze_sensitive=bool(getattr(product, "freeze_sensitive", False)),
        target_min_c=float(getattr(product, "target_min_c", 2.0)),
        target_max_c=float(getattr(product, "target_max_c", 8.0)))

    if simulated:
        assessment.freeze_detection = "simulated"
        assessment.adequacy = "inadequate"
        assessment.findings.append(
            "This feed is simulated. It can demonstrate the system's behaviour; "
            "it is not a measurement of anything physical.")
        return assessment

    if not spec.can_detect_freezing:
        assessment.freeze_detection = "blind"
        assessment.adequacy = "inadequate" if assessment.freeze_sensitive else "limited"
        assessment.findings.append(
            f"Operating range starts at {spec.min_c:.0f} degC, so a sub-zero "
            f"excursion is unrepresentable. 'No freeze event recorded' from this "
            f"probe means 'no freeze event MEASURABLE', and the two are not the "
            f"same claim.")
        if assessment.freeze_sensitive:
            assessment.findings.append(
                f"{assessment.product_name} is freeze-sensitive: freezing destroys "
                f"it irreversibly and a VVM shows nothing. This probe cannot guard "
                f"the failure that matters most for this product.")

    if not spec.meets_pqs_accuracy:
        assessment.adequacy = "inadequate"
        assessment.findings.append(
            f"Accuracy ±{spec.accuracy_c:.1f} degC against a "
            f"{assessment.target_max_c - assessment.target_min_c:.0f} degC window, "
            f"and WHO PQS E006 asks for ±{PQS_ACCURACY_REQUIREMENT_C} degC. A "
            f"reading of {assessment.target_max_c:.0f} degC could be "
            f"{assessment.target_max_c + spec.accuracy_c:.0f} degC.")
    elif spec.can_detect_freezing and not spec.verified:
        assessment.findings.append(
            "Meets the PQS accuracy bar on its datasheet. This installation has "
            "not yet verified it against a reference — an ice bath and a "
            "controlled 8 degC bath, ten readings each, closes that.")

    if spec.resolution_c > 0.5:
        assessment.adequacy = "inadequate"
        assessment.findings.append(
            f"Resolution {spec.resolution_c:.1f} degC cannot resolve movement "
            f"inside a {assessment.target_max_c - assessment.target_min_c:.0f} degC window.")

    return assessment


def qualify_verdict(verdict: dict, assessment: SensorAssessment) -> dict:
    """Attach what the instrument can support to a potency verdict.

    A `usable` verdict from a freeze-blind probe on a freeze-sensitive product is
    not usable — it is **unverified**, and this is where the two stop being
    conflated. The verdict is never upgraded here, only qualified.
    """
    qualified = dict(verdict)
    qualified["sensor_assessment"] = assessment.as_dict()
    qualified["freeze_detection"] = assessment.freeze_detection

    blind = assessment.freeze_detection == "blind" and assessment.freeze_sensitive
    if blind and verdict.get("status") == "usable":
        qualified["status"] = "review"
        qualified["reason"] = "freeze_detection_unavailable"
        qualified["detail"] = (
            f"No potency loss was recorded, but {assessment.sensor.name} cannot "
            f"measure below {assessment.sensor.min_c:.0f} degC and "
            f"{assessment.product_name} is destroyed "
            f"irreversibly by freezing. This consignment is UNVERIFIED rather "
            f"than passed: the instrument cannot support the claim. "
            + str(verdict.get("detail", "")))
        qualified["downgraded_by_sensor"] = True
    else:
        qualified["downgraded_by_sensor"] = False
    return qualified
