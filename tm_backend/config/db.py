"""
Database Saving Service

This service handles saving meter reading data to a PostgreSQL database.
It uses environment variables for database configuration and provides a simple interface
to save meter reading results.
"""

import os
import logging
import pandas as pd
from datetime import datetime
from typing import Dict, Any, Optional
from sqlalchemy import create_engine
from dotenv import load_dotenv

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

class DatabaseError(Exception):
    """Custom exception for database operations"""
    pass

def load_db_config() -> Dict[str, str]:
    """Load database configuration from environment variables"""
    load_dotenv()
    
    required_vars = {
        'DB_HOST': 'host',
        'DB_PORT': 'port',
        'DB_NAME': 'database',
        'DB_USER': 'user',
        'DB_PASSWORD': 'password',
        'DB_SCHEMA': 'schema'
    }
    
    config = {}
    missing_vars = []
    
    for env_var, config_key in required_vars.items():
        value = os.getenv(env_var)
        if value is None:
            missing_vars.append(env_var)
        config[config_key] = value
    
    if missing_vars:
        raise DatabaseError(f"Missing required environment variables: {', '.join(missing_vars)}")
    
    return config

def create_db_engine(config: Dict[str, str]):
    """Create SQLAlchemy engine from configuration"""
    try:
        conn_str = (
            f"postgresql://{config['user']}:{config['password']}"
            f"@{config['host']}:{config['port']}/{config['database']}"
        )
        return create_engine(conn_str)
    except Exception as e:
        raise DatabaseError(f"Failed to create database engine: {str(e)}")

def save_meter_reading(reading_data: Dict[str, Any]) -> bool:
    """
    Save meter reading data to PostgreSQL database.
    
    Args:
        reading_data (dict): Dictionary containing:
            - brand (str): Meter brand
            - serial (str): Meter serial number
            - meter_factor (int): Meter factor
            - client_number (str): Client identification number
            - ip (str): Meter IP address
            - success (bool): Whether the reading was successful
            - electrical_parameters (dict): Dictionary of electrical measurements
            - error (str, optional): Error message if failed
            
    Returns:
        bool: True if save was successful, False otherwise
    """
    try:
        logger.info("Starting to save meter reading data")
        
        # Prepare base data for saving
        data = {
            'read_timestamp': datetime.now(),
            'success': reading_data.get('success', False),
            'error': reading_data.get('error', ''),
            'client_number': reading_data.get('client_number', ''),
            'meter_factor': reading_data.get('meter_factor', 0),
            'brand': reading_data.get('brand', ''),
            'serial': reading_data.get('serial', ''),
            'ip': reading_data.get('ip', '')
        }
        
        # Add electrical parameters if reading was successful
        if reading_data.get('success', False):
            electrical_params = reading_data.get('electrical_parameters', {})
            
            # Individual voltage columns
            data.update({
                'voltage_va': electrical_params.get('Va', 0.0),
                'voltage_vb': electrical_params.get('Vb', 0.0),
                'voltage_vc': electrical_params.get('Vc', 0.0)
            })
            
            # Individual current columns
            data.update({
                'current_ia': electrical_params.get('Ia', 0.0),
                'current_ib': electrical_params.get('Ib', 0.0),
                'current_ic': electrical_params.get('Ic', 0.0)
            })
            
            # Individual angle columns
            data.update({
                'ang_vb_va': electrical_params.get('Ang Vb-Va', 0.0),
                'ang_vc_va': electrical_params.get('Ang Vc-Va', 0.0),
                'ang_ia_va': electrical_params.get('Ang Ia-Va', 0.0),
                'ang_ib_vb': electrical_params.get('Ang Ib-Vb', 0.0),
                'ang_ic_vc': electrical_params.get('Ang Ic-Vc', 0.0)
            })
        else:
            # Set all electrical parameters to 0.0 for failed readings
            data.update({
                'voltage_va': 0.0,
                'voltage_vb': 0.0,
                'voltage_vc': 0.0,
                'current_ia': 0.0,
                'current_ib': 0.0,
                'current_ic': 0.0,
                'ang_vb_va': 0.0,
                'ang_vc_va': 0.0,
                'ang_ia_va': 0.0,
                'ang_ib_vb': 0.0,
                'ang_ic_vc': 0.0
            })
        
        # Create DataFrame
        df = pd.DataFrame([data])
        logger.info(f"Created DataFrame with {len(df)} rows and {len(df.columns)} columns")
        logger.debug(f"DataFrame columns: {list(df.columns)}")
        
        # Load configuration and create engine
        config = load_db_config()
        engine = create_db_engine(config)
        
        # Write to database
        logger.info("Writing to database...")
        df.to_sql(
            'meter_readings',  # You can change this table name
            engine,
            schema=config['schema'],
            if_exists='append',
            index=False
        )
        
        logger.info("Data saved to database successfully!")
        return True
        
    except Exception as e:
        logger.error(f"Error saving to database: {e}")
        return False