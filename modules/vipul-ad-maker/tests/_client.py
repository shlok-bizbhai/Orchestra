"""Which client folder the tests use. Set AD_TEST_CLIENT to test another client."""
import os

CLIENT = os.environ.get("AD_TEST_CLIENT", "example-studio")
