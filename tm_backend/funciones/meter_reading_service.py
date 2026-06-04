"""
Universal Meter Reading Service

This service provides a unified interface to read data from both MICROSTAR and INHEMETER meters.
Designed to be used in serverless environments like AWS Lambda.

Main function: read_meter_data(input_data: dict) -> dict
"""

import socket
import time
import logging
import base64
import io
import os
from typing import Dict, Any, Optional, Tuple
from gurux_dlms.GXDLMSClient import GXDLMSClient
from gurux_dlms.enums import InterfaceType, Authentication
from gurux_dlms.objects import GXDLMSData, GXDLMSRegister
from tm_backend.config.db import save_meter_reading
import matplotlib.pyplot as plt
import numpy as np
import requests
from dotenv import load_dotenv

# Load environment variables
load_dotenv()

# Import service configuration
from tm_backend.config.service_config import (
    MICROSTAR_CONFIG,
    INHEMETER_CONFIG,
    LLC_HEADER_RESPONSE,
    APDU_GET_RESPONSE_NORMAL,
    TAG_STRUCTURE,
    TAG_INT8,
    TAG_INT16,
    TAG_UINT16,
    TAG_INT32,
    TAG_UINT32,
    TAG_STANDARD_UINT32,
    TAG_ENUM,
    TAG_GENERIC_INTEGER,
    TAG_OCTET_STRING,
    TAG_VISIBLE_STRING,
    REGISTER_VALUE_ATTRIBUTE_ID,
    REGISTER_SCALER_UNIT_ATTRIBUTE_ID,
    SOCKET_TIMEOUT
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)


class MeterReadingError(Exception):
    """Custom exception for meter reading errors"""
    pass


def calculate_inhemeter_client_address(meter_factor: str) -> int:
    """Calculate INHEMETER client address based on meter factor"""
    try:
        factor = float(meter_factor)
        return 1 if factor == 1 else 18
    except (ValueError, TypeError):
        return 1  # Default to 1 if factor is invalid


def get_meter_configuration(brand: str, meter_factor: str = None) -> Dict[str, Any]:
    """Get meter configuration based on brand"""
    brand_upper = brand.upper()
    
    if brand_upper == "MICROSTAR":
        return MICROSTAR_CONFIG.copy()
    elif brand_upper == "INHEMETER":
        config = INHEMETER_CONFIG.copy()
        if meter_factor:
            config["CLIENT_ADDRESS"] = calculate_inhemeter_client_address(meter_factor)
        else:
            config["CLIENT_ADDRESS"] = 1
        return config
    else:
        raise MeterReadingError(f"Unsupported meter brand: {brand}")


def create_dlms_client(config: Dict[str, Any]) -> GXDLMSClient:
    """Create and configure DLMS client"""
    client = GXDLMSClient(
        useLogicalNameReferencing=True,
        interfaceType=InterfaceType.HDLC
    )
    
    client.clientAddress = config["CLIENT_ADDRESS"]
    client.serverAddress = config["SERVER_ADDRESS"]
    client.authentication = config["AUTHENTICATION_TYPE"]
    
    if config.get("PASSWORD"):
        client.password = config["PASSWORD"].encode('ascii')
    
    return client


def establish_connection(ip: str, port: int) -> socket.socket:
    """Establish TCP connection with the meter"""
    try:
        logger.info(f"Attempting to connect to meter at {ip}:{port}")
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(SOCKET_TIMEOUT)
        sock.connect((ip, port))
        logger.info("Connection established successfully")
        return sock
    except socket.timeout:
        logger.error(f"Connection timed out for {ip}:{port}")
        raise MeterReadingError(f"Connection timed out - meter at {ip}:{port} is not responding")
    except ConnectionRefusedError:
        logger.error(f"Connection refused at port {port} for IP {ip}")
        raise MeterReadingError(f"Connection refused - meter at {ip} is reachable but port {port} is closed")
    except Exception as e:
        logger.error(f"Connection failed: {str(e)}")
        raise MeterReadingError(f"Failed to connect to meter at {ip}:{port} - {str(e)}")


def send_receive_data(sock: socket.socket, request_bytes: bytes, description: str) -> bytes:
    """Send request and receive response"""
    try:
        sock.sendall(request_bytes)
        response_bytes = sock.recv(2048)
        if not response_bytes:
            raise MeterReadingError(f"No response received for {description}")
        return response_bytes
    except socket.timeout:
        raise MeterReadingError(f"Timeout waiting for response for {description}")
    except Exception as e:
        raise MeterReadingError(f"Communication error for {description}: {str(e)}")


def generate_dlms_request(client: GXDLMSClient, request_type: str, *args) -> bytes:
    """Generate DLMS request using Gurux client"""
    try:
        data = None
        if request_type == "SNRM":
            data = client.snrmRequest()
        elif request_type == "AARQ":
            data = client.aarqRequest()
        elif request_type == "GET":
            target_object, attr_id = args
            data = client.read(target_object, attr_id)
        else:
            raise MeterReadingError(f"Unknown request type: {request_type}")

        if isinstance(data, list) and data:
            return bytes(data[0])
        elif isinstance(data, (bytes, bytearray)):
            return bytes(data)
        else:
            raise MeterReadingError(f"Failed to generate request for {request_type}")
    except Exception as e:
        raise MeterReadingError(f"Error generating {request_type} request: {str(e)}")


def perform_dlms_handshake(sock: socket.socket, client: GXDLMSClient) -> None:
    """Perform DLMS handshake with the meter"""
    logger.info("Starting DLMS handshake")
    # Send SNRM request
    snrm_bytes = generate_dlms_request(client, "SNRM")
    logger.debug("Sending SNRM request")
    send_receive_data(sock, snrm_bytes, "SNRM/UA")
    
    # Send AARQ request
    logger.debug("Sending AARQ request")
    aarq_bytes = generate_dlms_request(client, "AARQ")
    send_receive_data(sock, aarq_bytes, "AARQ/AARE")
    logger.info("DLMS handshake completed successfully")


def extract_apdu_data_payload(response_bytes: bytes) -> Optional[bytes]:
    """Extract APDU data payload from HDLC response"""
    if (not response_bytes or 
        not response_bytes.startswith(b'\x7e') or 
        not response_bytes.endswith(b'\x7e') or 
        len(response_bytes) < 10):
        return None
    
    # Look for LLC header
    llc_header_index = response_bytes.find(LLC_HEADER_RESPONSE)
    if llc_header_index == -1:
        return None
    
    llc_header_len = len(LLC_HEADER_RESPONSE)
    apdu_start_index = llc_header_index + llc_header_len
    apdu = response_bytes[apdu_start_index:-3]  # Remove FCS and end flag
    
    # Check for GET response normal with success
    if (len(apdu) > 4 and 
        apdu[0] == APDU_GET_RESPONSE_NORMAL and 
        apdu[1] == 0x01 and 
        apdu[3] == 0x00):
        return apdu[4:]
    # Check for GET response normal with error
    elif (len(apdu) > 4 and 
          apdu[0] == APDU_GET_RESPONSE_NORMAL and 
          apdu[1] == 0x01 and 
          apdu[3] == 0x01):
        return None  # OBIS code not supported
    else:
        # For simpler responses, return APDU directly
        return apdu if len(apdu) >= 1 else None


def parse_serial_number(response_bytes: bytes) -> Optional[str]:
    """Parse serial number from GET response"""
    data_payload = extract_apdu_data_payload(response_bytes)
    if data_payload is None:
        return None

    if len(data_payload) < 2:
        return None

    tag = data_payload[0]
    if tag not in (TAG_OCTET_STRING, TAG_VISIBLE_STRING):
        return None
    
    try:
        length = data_payload[1]
        if len(data_payload) < 2 + length:
            return None
        
        value_octets = data_payload[2:2 + length]
        return value_octets.decode('ascii', errors='ignore').strip()
    except Exception:
        return None


def parse_dlms_typed_value(data_payload: bytes) -> Optional[int]:
    """Parse DLMS typed value from data payload"""
    if not data_payload:
        logger.debug("No data payload to parse in _parse_dlms_typed_value")
        return None
    
    tag = data_payload[0]
    value_bytes = data_payload[1:]
    val: Optional[int] = None

    try:
        if tag == TAG_INT8:
            if len(value_bytes) >= 1: 
                val = int.from_bytes(value_bytes[:1], byteorder='big', signed=True)
        elif tag == TAG_UINT16:
            if len(value_bytes) >= 2: 
                val = int.from_bytes(value_bytes[:2], byteorder='big', signed=False)
        elif tag == TAG_INT32:
            if len(value_bytes) >= 4: 
                val = int.from_bytes(value_bytes[:4], byteorder='big', signed=True)
        elif tag == TAG_UINT32:
            if len(value_bytes) >= 2: 
                val = int.from_bytes(value_bytes[:2], byteorder='big', signed=False)
        elif tag == TAG_STANDARD_UINT32:
            if len(value_bytes) >= 4:
                val = int.from_bytes(value_bytes[:4], byteorder='big', signed=False)
        elif tag == TAG_GENERIC_INTEGER:
            if len(value_bytes) == 3:
                val = int.from_bytes(value_bytes, byteorder='big', signed=False) 
            elif len(value_bytes) == 4:
                val = int.from_bytes(value_bytes, byteorder='big', signed=False) 
            else:
                logger.warning(f"Tag {TAG_GENERIC_INTEGER:#02x} with unexpected value length {len(value_bytes)}: {value_bytes.hex()}")
        else:
            logger.warning(f"Unhandled data tag {tag:#02x} in _parse_dlms_typed_value.")
    except IndexError:
        logger.error(f"Not enough bytes to parse for tag {tag:#02x}, value_bytes: {value_bytes.hex()}")
        return None
        
    if val is None and value_bytes:
        logger.warning(f"Could not parse value for tag {tag:#02x} with value_bytes: {value_bytes.hex()}")
    
    return val


def parse_scaler_unit(data_payload: bytes) -> Optional[Tuple[int, int]]:
    """Parse scaler and unit from data payload"""
    if (not data_payload or 
        len(data_payload) != 6 or
        data_payload[0] != TAG_STRUCTURE or 
        data_payload[1] != 0x02 or
        data_payload[2] != TAG_INT8 or 
        data_payload[4] != TAG_ENUM):
        return None
    
    try:
        scaler = int.from_bytes([data_payload[3]], byteorder='big', signed=True)
        unit_enum = int(data_payload[5])
        return scaler, unit_enum
    except Exception:
        return None


def read_serial_number(sock: socket.socket, client: GXDLMSClient, config: Dict[str, Any]) -> str:
    """Read meter serial number"""
    logger.info("Reading meter serial number")
    serial_obj = GXDLMSData(config["SERIAL_NUMBER_OBIS"])
    request_bytes = generate_dlms_request(client, "GET", serial_obj, config["SERIAL_NUMBER_ATTRIBUTE_ID"])
    response_bytes = send_receive_data(sock, request_bytes, "Serial Number")
    
    serial = parse_serial_number(response_bytes)
    if not serial:
        logger.error("Failed to parse serial number")
        raise MeterReadingError("Failed to parse serial number from response")
    
    logger.info(f"Serial number read successfully: {serial}")
    return serial


def read_electrical_parameters(sock: socket.socket, client: GXDLMSClient, config: Dict[str, Any]) -> Dict[str, float]:
    """Read electrical parameters from the meter"""
    logger.info("Starting to read electrical parameters")
    results = {}
    obis_targets = config["OBIS_TARGETS"]
    
    for obis_code, description in obis_targets.items():
        try:
            logger.debug(f"Reading parameter: {description} (OBIS: {obis_code})")
            target_register = GXDLMSRegister(obis_code)
            
            # Read value (attribute 2)
            value_request = generate_dlms_request(client, "GET", target_register, REGISTER_VALUE_ATTRIBUTE_ID)
            value_response = send_receive_data(sock, value_request, f"{description} Value")
            value_payload = extract_apdu_data_payload(value_response)
            
            if not value_payload:
                logger.warning(f"Parameter not supported: {description}")
                results[description] = 0.000
                continue
                
            raw_value = parse_dlms_typed_value(value_payload)
            if raw_value is None:
                logger.warning(f"Failed to parse value for: {description}")
                results[description] = 0.0
                continue
            
            # Read scaler/unit (attribute 3)
            scaler_request = generate_dlms_request(client, "GET", target_register, REGISTER_SCALER_UNIT_ATTRIBUTE_ID)
            scaler_response = send_receive_data(sock, scaler_request, f"{description} Scaler/Unit")
            scaler_payload = extract_apdu_data_payload(scaler_response)
            
            if not scaler_payload:
                logger.debug(f"No scaling information for: {description}")
                results[description] = float(f"{raw_value:.3f}")
                continue
                
            scaler_unit = parse_scaler_unit(scaler_payload)
            if not scaler_unit:
                logger.warning(f"Failed to parse scaler/unit for: {description}")
                results[description] = float(f"{raw_value:.3f}")
                continue
            
            scaler, unit_enum = scaler_unit
            
            # Apply scaling
            try:
                physical_value = raw_value * (10 ** scaler)
                results[description] = float(f"{physical_value:.3f}")
                logger.debug(f"Successfully read {description}: {results[description]}")
            except (OverflowError, Exception) as e:
                logger.error(f"Scaling error for {description}: {str(e)}")
                results[description] = 0.0
                
        except Exception as e:
            logger.error(f"Error reading parameter {description}: {str(e)}")
            results[description] = 0.0
    
    logger.info("Completed reading electrical parameters")
    return results


def generate_polar_plot(electrical_parameters: Dict[str, float], serial_number: str, ip: str) -> Optional[str]:
    """
    Generate a polar plot (phasor diagram) from electrical parameters and return as base64 string.
    
    Args:
        electrical_parameters: Dictionary containing voltage, current, and angle measurements
        serial_number: Meter serial number for plot title
        ip: Meter IP address for plot title
    
    Returns:
        Base64 encoded PNG image string, or None if generation fails
    """
    try:
        logger.info(f"Generating polar plot for serial: {serial_number}, IP: {ip}")
        
        # Map the electrical parameters to expected format
        voltage_data = {
            'Va': f"{electrical_parameters.get('Va', 0):.3f}",
            'Vb': f"{electrical_parameters.get('Vb', 0):.3f}",
            'Vc': f"{electrical_parameters.get('Vc', 0):.3f}",
            'Ia': f"{electrical_parameters.get('Ia', 0):.3f}",
            'Ib': f"{electrical_parameters.get('Ib', 0):.3f}",
            'Ic': f"{electrical_parameters.get('Ic', 0):.3f}",
            'Ang Vb-Va': f"{electrical_parameters.get('AngVAB', 0):.1f}",
            'Ang Vc-Va': f"{electrical_parameters.get('AngVAC', 0):.1f}",
            'Ang Ia-Va': f"{electrical_parameters.get('AngIVA', 0):.1f}",
            'Ang Ib-Vb': f"{electrical_parameters.get('AngIVB', 0):.1f}",
            'Ang Ic-Vc': f"{electrical_parameters.get('AngIVC', 0):.1f}"
        }
        
        # Extract voltage values
        va = float(voltage_data['Va'])
        vb = float(voltage_data['Vb'])
        vc = float(voltage_data['Vc'])
        logger.debug(f"Extracted voltages - Va: {va}V, Vb: {vb}V, Vc: {vc}V")
        
        # Extract voltage angles
        ang_vb = float(voltage_data['Ang Vb-Va'])
        ang_vc = float(voltage_data['Ang Vc-Va'])
        logger.debug(f"Extracted voltage angles - Ang Vb-Va: {ang_vb}°, Ang Vc-Va: {ang_vc}°")
        
        # Extract current values
        ia = float(voltage_data['Ia'])
        ib = float(voltage_data['Ib'])
        ic = float(voltage_data['Ic'])
        logger.debug(f"Extracted currents - Ia: {ia}A, Ib: {ib}A, Ic: {ic}A")
        
        # Extract current angles
        ang_ia = float(voltage_data['Ang Ia-Va'])
        ang_ib = float(voltage_data['Ang Ib-Vb'])
        ang_ic = float(voltage_data['Ang Ic-Vc'])
        logger.debug(f"Extracted current angles - Ang Ia-Va: {ang_ia}°, Ang Ib-Vb: {ang_ib}°, Ang Ic-Vc: {ang_ic}°")
        
        # Calculate current angles relative to Va reference
        ang_ib_abs = (ang_vb + ang_ib) % 360
        ang_ic_abs = (ang_vc + ang_ic) % 360
        logger.debug(f"Calculated absolute current angles - Ib: {ang_ib_abs}°, Ic: {ang_ic_abs}°")
        
        # Scale currents to be visible alongside voltages
        max_voltage = max(va, vb, vc)
        max_current = max(ia, ib, ic)
        logger.debug(f"Max voltage: {max_voltage}V, Max current: {max_current}A")
        
        # If all currents are zero, use a small default scale to avoid division by zero
        current_scale_factor = max_voltage * 0.1 if max_current == 0 else max_voltage / max_current * 0.8
        ia_scaled = ia * current_scale_factor
        ib_scaled = ib * current_scale_factor
        ic_scaled = ic * current_scale_factor
        logger.debug(f"Current scale factor: {current_scale_factor}, Scaled currents - Ia: {ia_scaled}, Ib: {ib_scaled}, Ic: {ic_scaled}")
        
        # Convert angles to radians for plotting
        theta_v1 = np.radians(0)
        theta_v2 = np.radians(ang_vb)
        theta_v3 = np.radians(ang_vc)
        theta_i1 = np.radians(ang_ia)
        theta_i2 = np.radians(ang_ib_abs)
        theta_i3 = np.radians(ang_ic_abs)
        logger.debug(f"Converted to radians - V angles: {[theta_v1, theta_v2, theta_v3]}, I angles: {[theta_i1, theta_i2, theta_i3]}")
        
        logger.info("Creating polar plot...")
        # Create polar plot
        fig, ax = plt.subplots(subplot_kw={'projection': 'polar'}, figsize=(10, 8))
        
        # Set zero angle to point upward and clockwise rotation
        ax.set_theta_zero_location('N')
        ax.set_theta_direction(-1)
        
        # Set angular grid
        angles = np.arange(0, 360, 30)
        ax.set_thetagrids(angles, labels=[f'{int(x)}°' for x in angles])
        
        # Hide radial labels but keep the grid
        ax.set_rticks([])
        
        logger.info("Plotting voltage vectors...")
        # Plot voltage vectors
        ax.plot([0, theta_v1], [0, va], 'r-', linewidth=2, label=f'Va: {va:.1f}V ∠0°')
        ax.plot([0, theta_v2], [0, vb], 'g-', linewidth=2, label=f'Vb: {vb:.1f}V ∠{ang_vb:.1f}°')
        ax.plot([0, theta_v3], [0, vc], 'b-', linewidth=2, label=f'Vc: {vc:.1f}V ∠{ang_vc:.1f}°')
        
        logger.info("Plotting current vectors...")
        # Plot current vectors
        ax.plot([0, theta_i1], [0, ia_scaled], 'r--', linewidth=2, label=f'Ia: {ia:.2f}A ∠{ang_ia:.1f}°')
        ax.plot([0, theta_i2], [0, ib_scaled], 'g--', linewidth=2, label=f'Ib: {ib:.2f}A ∠{ang_ib_abs:.1f}°')
        ax.plot([0, theta_i3], [0, ic_scaled], 'b--', linewidth=2, label=f'Ic: {ic:.2f}A ∠{ang_ic_abs:.1f}°')
        
        # Add arrow heads
        ax.plot(theta_v1, va, 'r.', markersize=8)
        ax.plot(theta_v2, vb, 'g.', markersize=8)
        ax.plot(theta_v3, vc, 'b.', markersize=8)
        ax.plot(theta_i1, ia_scaled, 'r.', markersize=8, markerfacecolor='none')
        ax.plot(theta_i2, ib_scaled, 'g.', markersize=8, markerfacecolor='none')
        ax.plot(theta_i3, ic_scaled, 'b.', markersize=8, markerfacecolor='none')
        
        # Set plot limits and grid
        ax.set_rlim(0, max(va, vb, vc) * 1.2)
        ax.grid(True)
        
        # Add legend
        ax.legend(loc='center left', bbox_to_anchor=(1.1, 0.5), fontsize=10, 
                 title=f'Serial: {serial_number}\nIP: {ip}')
        
        # Adjust layout
        plt.tight_layout()
        
        # Convert plot to base64
        logger.info("Converting plot to base64...")
        buffer = io.BytesIO()
        plt.savefig(buffer, format='png', dpi=150, bbox_inches='tight')
        buffer.seek(0)
        
        # Encode to base64
        image_base64 = base64.b64encode(buffer.getvalue()).decode('utf-8')
        
        # Clean up
        plt.close(fig)
        buffer.close()
        
        logger.info("Polar plot generated successfully!")
        return image_base64
        
    except Exception as e:
        logger.error(f"Error generating polar plot: {str(e)}")
        return None


def upload_to_s3(base64_content: str, serial_number: str) -> Optional[str]:
    """
    Upload base64 image content to S3 and return the URL.
    
    Args:
        base64_content: Base64 encoded image content
        serial_number: Meter serial number for filename
    
    Returns:
        S3 URL if successful, None if failed
    """
    try:
        logger.info(f"Uploading diagram to S3 for serial: {serial_number}")
        
        # S3 API configuration from environment variable
        s3_url = os.getenv('S3_URL')
        if not s3_url:
            logger.error("S3_URL environment variable is not set")
            return None
        
        url = s3_url
        
        # Generate filename with timestamp
        import datetime
        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"phasor_diagram_{serial_number}_{timestamp}.png"
        
        # Headers
        headers = {
            'api-key': os.getenv('S3_API_KEY', ''),
            'Content-Type': 'application/json',
        }
        
        # Request data
        data = {
            "path": filename,
            "file": base64_content
        }
        
        # Make the request
        logger.debug(f"Making S3 upload request for file: {filename}")
        response = requests.post(url, headers=headers, json=data, timeout=30)
        
        if response.status_code in [200, 201]:
            # For status 201, the response text might be the URL directly
            if response.status_code == 201:
                s3_url = response.text.strip()
                if s3_url and s3_url.startswith('http'):
                    logger.info(f"Successfully uploaded to S3: {s3_url}")
                    return s3_url
            
            # Try to parse JSON response
            try:
                response_data = response.json()
                s3_url = response_data.get('url')
                if s3_url:
                    logger.info(f"Successfully uploaded to S3: {s3_url}")
                    return s3_url
            except:
                pass
            
            logger.error("S3 response missing URL field or invalid format")
            return None
        else:
            logger.error(f"S3 upload failed with status {response.status_code}: {response.text}")
            return None
            
    except Exception as e:
        logger.error(f"Error uploading to S3: {str(e)}")
        return None


def read_meter_data(input_data: Dict[str, Any]) -> Dict[str, Any]:
    """
    Main function to read meter data from both MICROSTAR and INHEMETER brands.
    
    Args:
        input_data (dict): Input parameters containing:
            - brand (str): "MICROSTAR" or "INHEMETER"
            - ip (str): IP address of the meter
            - serial_number (str): Expected serial number (for validation)
            - meter_factor (str, optional): Meter factor for INHEMETER client address calculation
            - generate_diagram (bool, optional): Whether to generate polar plot diagram (default: False)
    
    Returns:
        dict: Response containing:
            - success (bool): Whether the operation was successful
            - serial_number (str): Meter serial number
            - electrical_parameters (dict): Dictionary of electrical parameters
            - url_diagram (str, optional): S3 URL of the generated polar plot diagram
            - error (str, optional): Error message if failed
    """
    
    logger.info(f"Starting meter reading for brand: {input_data.get('brand', 'UNKNOWN')}")
    
    # Validate input
    required_fields = ["brand", "ip", "serial_number"]
    for field in required_fields:
        if field not in input_data:
            logger.error(f"Missing required field: {field}")
            return {
                "success": False,
                "error": f"Missing required field: {field}",
                "serial_number": None,
                "electrical_parameters": {}
            }
    
    brand = input_data["brand"]
    ip = input_data["ip"]
    expected_serial = input_data["serial_number"]
    meter_factor = input_data.get("meter_factor")
    
    sock = None
    
    try:
        # Get meter configuration
        logger.info(f"Getting configuration for {brand} meter")
        config = get_meter_configuration(brand, meter_factor)
        
        # Create DLMS client
        logger.info("Creating DLMS client")
        client = create_dlms_client(config)
        
        # Establish connection
        sock = establish_connection(ip, config["PORT"])
        
        # Perform handshake
        perform_dlms_handshake(sock, client)
        
        # Read serial number
        serial_number = read_serial_number(sock, client, config)
        
        # Read electrical parameters
        electrical_parameters = read_electrical_parameters(sock, client, config)
        
        logger.info("Meter reading completed successfully")
        result = {
            "success": True,
            "serial_number": serial_number,
            "electrical_parameters": electrical_parameters,
            "url_diagram": None,
            "error": None
        }
        
        # Generate diagram if requested
        generate_diagram = input_data.get("generate_diagram", False)
        if generate_diagram:
            logger.info("Generating polar plot diagram...")
            try:
                # Generate the polar plot
                base64_image = generate_polar_plot(electrical_parameters, serial_number, ip)
                if base64_image:
                    # Upload to S3
                    s3_url = upload_to_s3(base64_image, serial_number)
                    if s3_url:
                        result["url_diagram"] = s3_url
                        logger.info(f"Diagram generated and uploaded successfully: {s3_url}")
                    else:
                        logger.warning("Failed to upload diagram to S3")
                else:
                    logger.warning("Failed to generate polar plot diagram")
            except Exception as e:
                logger.error(f"Error in diagram generation process: {str(e)}")
                # Continue with normal response, diagram remains None
        
        # Prepare data for database saving
        db_data = {
            "brand": brand,
            "serial": serial_number,
            "meter_factor": int(meter_factor),
            "client_number": input_data.get("client_number", ""),
            "ip": ip,
            "success": True,
            "electrical_parameters": electrical_parameters
        }
        
        # Save to database
        logger.info("Saving meter reading to database...")
        save_success = save_meter_reading(db_data)
        if not save_success:
            logger.warning("Failed to save meter reading to database")
            result["db_save_error"] = "Failed to save to database"
        
        return result
        
    except MeterReadingError as e:
        error_result = {
            "success": False,
            "error": str(e),
            "serial_number": None,
            "electrical_parameters": {},
            "url_diagram": None
        }
        
        # Save failed reading to database
        db_data = {
            "brand": brand,
            "serial": expected_serial,
            "meter_factor": int(meter_factor),
            "client_number": input_data.get("client_number", ""),
            "ip": ip,
            "success": False,
            "error": str(e),
            "electrical_parameters": {}
        }
        save_meter_reading(db_data)
        
        return error_result
        
    except Exception as e:
        error_result = {
            "success": False,
            "error": f"Unexpected error: {str(e)}",
            "serial_number": None,
            "electrical_parameters": {},
            "url_diagram": None
        }
        
        # Save failed reading to database
        db_data = {
            "brand": brand,
            "serial": expected_serial,
            "meter_factor": int(meter_factor),
            "client_number": input_data.get("client_number", ""),
            "ip": ip,
            "success": False,
            "error": f"Unexpected error: {str(e)}",
            "electrical_parameters": {}
        }
        save_meter_reading(db_data)
        
        return error_result
        
    finally:
        if sock:
            try:
                sock.close()
                logger.info("Socket connection closed")
            except Exception as e:
                logger.error(f"Error closing socket: {str(e)}")


# Example usage for testing
if __name__ == "__main__":
    # Test with MICROSTAR
    microstar_input = {
        "brand": "MICROSTAR",
        "ip": "10.196.0.50",
        "serial_number": "22111120",
        "client_number": "CO1150000233",
        "meter_factor": "1",
        "generate_diagram": True
    }
    
    # # Test with INHEMETER
    # inhemeter_input = {
    #     "brand": "INHEMETER",
    #     "ip": "10.87.212.210",
    #     "serial_number": "037243188028",
    #     "client_number": "CO0100004449",
    #     "meter_factor": "1"
    # }
    
    print("Testing MICROSTAR meter...")
    result = read_meter_data(microstar_input)
    print(f"Result: {result}")
    
    # print("\nTesting INHEMETER meter...")
    # result = read_meter_data(inhemeter_input)
    # print(f"Result: {result}") 
