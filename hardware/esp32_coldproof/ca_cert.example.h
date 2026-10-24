// Template for ca_cert.h. Copy to ca_cert.h and paste the PEM certificate of the
// authority that signed your MQTT broker's certificate between the quotes.
// It is a public certificate, not a secret, but it is specific to your
// installation, so ca_cert.h is git-ignored like secrets.h.
#pragma once
const char* BROKER_CA_PEM = R"PEM(
-----BEGIN CERTIFICATE-----
...paste your CA certificate here...
-----END CERTIFICATE-----
)PEM";
