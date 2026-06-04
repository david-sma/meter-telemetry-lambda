import json
from tm_backend.funciones.meter_reading_service import read_meter_data

def lambda_handler(event, context):
    """
    Espera un JSON con los parámetros necesarios para la lectura y el cálculo fasorial.
    Ejemplo de event['body']:
    {
        "brand": "MICROSTAR",
        "ip": "192.168.1.10",
        "serial": "123456",
        "meter_factor": "...",
        "client_number": "...",
        "generate_diagram": true  // opcional: genera diagrama polar y lo sube a S3
    }
    """
    try:
        body = event.get("body")
        if isinstance(body, str):
            body = json.loads(body)
        # Ejecutar lectura
        lectura_result = read_meter_data(body)
        return {
            "statusCode": 200,
            "body": json.dumps({
                "lectura": lectura_result,
            })
        }
    except Exception as e:
        return {
            "statusCode": 500,
            "body": json.dumps({"error": str(e)})
        } 