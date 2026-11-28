import os

# Never touch real AWS / Google from tests
os.environ.update({
    "AWS_ACCESS_KEY_ID": "testing", "AWS_SECRET_ACCESS_KEY": "testing",
    "AWS_SESSION_TOKEN": "testing", "AWS_DEFAULT_REGION": "eu-north-1",
    "GOOGLE_API_KEY": "test-key", "COHERE_API_KEY": "test-key",
    "LANGFUSE_ENABLED": "false",  # never send traces from tests
})

import mongomock
import pytest
from fastapi.testclient import TestClient
from moto import mock_aws

from ai_agent.api import deps
from ai_agent.main import app
from helper.database import connect_to_s3 as s3


@pytest.fixture
def s3_bucket():
    with mock_aws():
        s3._s3_client = None
        s3.get_s3_client().create_bucket(
            Bucket=s3.S3_BUCKET_NAME,
            CreateBucketConfiguration={"LocationConstraint": s3.AWS_REGION},
        )
        yield
        s3._s3_client = None


@pytest.fixture
def db():
    return mongomock.MongoClient()["threadline_test"]


@pytest.fixture
def client(db, s3_bucket):
    app.dependency_overrides[deps.get_db] = lambda: db
    yield TestClient(app)
    app.dependency_overrides.clear()
