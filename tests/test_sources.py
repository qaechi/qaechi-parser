# SPDX-FileCopyrightText: 2026 Taeyong Kang and qaechi-parser contributors
#
# SPDX-License-Identifier: Apache-2.0

"""The S3 source against a real S3 API on localhost (moto's server), the way an S3-compatible
store such as MinIO is reached: QAECHI_S3_ENDPOINT_URL plus path-style addressing."""

import os

import pytest

from qaechi.parser import sources

pytest.importorskip("boto3")
moto_server = pytest.importorskip("moto.server")


@pytest.fixture(scope="module")
def endpoint():
    server = moto_server.ThreadedMotoServer(ip_address="127.0.0.1", port=0, verbose=False)
    server.start()
    host, port = server.get_host_and_port()
    yield f"http://{host}:{port}"
    server.stop()


@pytest.fixture
def bucket(endpoint, monkeypatch):
    import boto3

    for name, value in (("AWS_ACCESS_KEY_ID", "test"), ("AWS_SECRET_ACCESS_KEY", "test"),
                        ("AWS_DEFAULT_REGION", "us-east-1")):
        monkeypatch.setenv(name, value)
    monkeypatch.setenv("QAECHI_S3_ENDPOINT_URL", endpoint)
    s3 = boto3.client("s3", endpoint_url=endpoint)
    name = f"docs-{os.urandom(4).hex()}"
    s3.create_bucket(Bucket=name)
    return s3, name


def test_s3_wins_over_the_other_backends(monkeypatch, tmp_path):
    monkeypatch.setenv("QAECHI_SOURCE_DIR", str(tmp_path))
    monkeypatch.setenv("QAECHI_SOURCE_URL", "https://storage.example.com/b")
    monkeypatch.setenv("QAECHI_SOURCE_S3", "s3://docs")
    assert sources.backend() == "s3"


def test_reads_an_object_under_the_prefix(bucket, monkeypatch):
    s3, name = bucket
    s3.put_object(Bucket=name, Key="inbox/2026/ledger.csv", Body=b"a,b\n1,2\n")
    monkeypatch.setenv("QAECHI_SOURCE_S3", f"s3://{name}/inbox/")
    got = sources.fetch("2026/ledger.csv")
    try:
        assert got.temporary and got.path.endswith(".csv")
        with open(got.path, "rb") as f:
            assert f.read() == b"a,b\n1,2\n"
    finally:
        os.unlink(got.path)


def test_bucket_without_prefix(bucket, monkeypatch):
    s3, name = bucket
    s3.put_object(Bucket=name, Key="a.txt", Body=b"x")
    monkeypatch.setenv("QAECHI_SOURCE_S3", f"s3://{name}")
    got = sources.fetch("a.txt")
    os.unlink(got.path)


def test_missing_object_is_source_not_found(bucket, monkeypatch):
    _, name = bucket
    monkeypatch.setenv("QAECHI_SOURCE_S3", f"s3://{name}/inbox")
    with pytest.raises(sources.SourceError, match="source not found: nope.csv"):
        sources.fetch("nope.csv")


def test_too_large_object_is_refused(bucket, monkeypatch):
    s3, name = bucket
    s3.put_object(Bucket=name, Key="big.bin", Body=b"0" * (1024 * 1024 + 1))
    monkeypatch.setenv("QAECHI_SOURCE_S3", f"s3://{name}")
    monkeypatch.setenv("QAECHI_SOURCE_MAX_MB", "1")
    with pytest.raises(sources.SourceError, match="larger than 1 MB"):
        sources.fetch("big.bin")


def test_path_traversal_is_rejected_before_any_request(monkeypatch):
    monkeypatch.setenv("QAECHI_SOURCE_S3", "s3://docs/inbox")
    with pytest.raises(sources.SourceError, match="invalid source path"):
        sources.fetch("../other/secret.csv")


@pytest.mark.parametrize("uri", ["docs/inbox", "s3://", "s3:///inbox", "https://docs"])
def test_bad_uri_is_a_clear_error(monkeypatch, uri):
    monkeypatch.setenv("QAECHI_SOURCE_S3", uri)
    with pytest.raises(sources.SourceError, match="QAECHI_SOURCE_S3 must look like"):
        sources.fetch("a.csv")
