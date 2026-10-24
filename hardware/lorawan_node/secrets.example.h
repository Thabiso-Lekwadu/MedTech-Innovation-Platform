// Template for secrets.h (git-ignored). The easy way to make secrets.h is the
// helper, which takes the hex values exactly as ChirpStack shows them:
//
//   python hardware/lorawan_node/make_secrets.py --dev-eui <DevEUI>
//          --app-key <Application key> --nwk-key <Network key>
//
// Or copy this file to secrets.h and fill in THIS node's values by hand.
//
// Every node has its own DevEUI and keys. Never reuse keys between nodes, and
// never put real values in this file: anything committed to git stays in the
// repository's history.
//
// ChirpStack device profile: LoRaWAN MAC version 1.1.0, OTAA, region EU868.
// In ChirpStack, a 1.1 device shows two keys under "OTAA keys": the
// Application key and the Network key. Both are needed.
#pragma once

// JoinEUI (called AppEUI before LoRaWAN 1.1). All zeros is the
// recommended value for a private network such as this one.
#define SECRET_JOIN_EUI   0x0000000000000000ULL

// The DevEUI ChirpStack shows for this device (16 hex digits).
#define SECRET_DEV_EUI    0x0000000000000000ULL

// 16 bytes each, most significant byte first, as ChirpStack shows them
// (2b7e15... becomes 0x2b, 0x7e, 0x15, ...).
#define SECRET_APP_KEY    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, \
                          0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
#define SECRET_NWK_KEY    0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, \
                          0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
