# Use the official AWS Lambda Python 3.11 base image
FROM public.ecr.aws/lambda/python:3.11

# Copy the requirements file first to leverage Docker layer caching
COPY requirements.txt ${LAMBDA_TASK_ROOT}

# Install dependencies directly into the task root for maximum compatibility.
# This is the most reliable method for AWS Lambda.
RUN pip install --no-cache-dir -r ${LAMBDA_TASK_ROOT}/requirements.txt --target ${LAMBDA_TASK_ROOT}

# Copy the rest of the Lambda application code
COPY handler.py ${LAMBDA_TASK_ROOT}
COPY tm_backend ${LAMBDA_TASK_ROOT}/tm_backend

# Set the command to your handler, which AWS Lambda will invoke
CMD [ "handler.lambda_handler" ]
