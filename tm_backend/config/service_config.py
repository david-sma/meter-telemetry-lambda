"""
Minimal configuration file for the universal meter reading service.
Contains only the necessary constants and configurations for both MICROSTAR and INHEMETER meters
"""

import os

from gurux_dlms.enums import Authentication

# --- Protocol Constants ---
LLC_HEADER_RESPONSE: bytes = b'\xE6\xE7\x00'
APDU_GET_RESPONSE_NORMAL: int = 0xC4

# --- DLMS Data Type Tags ---
TAG_STRUCTURE: int = 0x02
TAG_INT8: int = 0x0F
TAG_INT16: int = 0x10 
TAG_UINT16: int = 0x10
TAG_INT32: int = 0x04 
TAG_UINT32: int = 0x12
TAG_STANDARD_UINT32: int = 0x06
TAG_ENUM: int = 0x16
TAG_GENERIC_INTEGER: int = 0x05
TAG_OCTET_STRING: int = 0x0A
TAG_VISIBLE_STRING: int = 0x09

# --- Common Attribute IDs ---
REGISTER_VALUE_ATTRIBUTE_ID: int = 2
REGISTER_SCALER_UNIT_ATTRIBUTE_ID: int = 3

# --- MICROSTAR Configuration ---
MICROSTAR_CONFIG = {
    "PORT": 5000,
    "CLIENT_ADDRESS": 16,
    "SERVER_ADDRESS": 1,
    "AUTHENTICATION_TYPE": Authentication.NONE,
    "PASSWORD": None,
    "SERIAL_NUMBER_OBIS": "1.0.0.0.0.255",
    "SERIAL_NUMBER_ATTRIBUTE_ID": 2,
    "OBIS_TARGETS": {
        "1.1.31.7.0.255": "Ia",
        "1.1.51.7.0.255": "Ib",
        "1.1.71.7.0.255": "Ic",
        "1.1.32.7.0.255": "Va",
        "1.1.52.7.0.255": "Vb",
        "1.1.72.7.0.255": "Vc",
        "1.1.81.7.1.255": "AngVAB",
        "1.1.81.7.2.255": "AngVAC",
        "1.1.81.7.4.255": "AngIVA",
        "1.1.81.7.15.255": "AngIVB",
        "1.1.81.7.26.255": "AngIVC",
    }
}

# --- INHEMETER Configuration ---
INHEMETER_CONFIG = {
    "PORT": 4000,
    "SERVER_ADDRESS": 1,
    "AUTHENTICATION_TYPE": Authentication.LOW,
    "PASSWORD": os.getenv("INHEMETER_DLMS_PASSWORD"),
    "SERIAL_NUMBER_OBIS": "0.0.96.1.0.255",
    "SERIAL_NUMBER_ATTRIBUTE_ID": 2,
    "OBIS_TARGETS": {
        "1.0.31.7.0.255": "Ia",
        "1.0.51.7.0.255": "Ib",
        "1.0.71.7.0.255": "Ic",
        "1.0.32.7.0.255": "Va",
        "1.0.52.7.0.255": "Vb",
        "1.0.72.7.0.255": "Vc",
        "1.0.81.7.1.255": "AngVAB",
        "1.0.81.7.2.255": "AngVAC",
        "1.0.81.7.4.255": "AngIVA",
        "1.0.81.7.15.255": "AngIVB",
        "1.0.81.7.26.255": "AngIVC",
    }
}

# --- Socket Configuration ---
SOCKET_TIMEOUT = 10  # seconds 
