"""Verify the public YOLO fallback without downloading model files."""
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import MagicMock, patch

import gdown

from mocap.models import BY_KEY, YOLO_PUBLIC_RELEASE, _receive_model


class YoloDownloadFallbackTests(TestCase):
    def test_drive_failure_uses_official_release_and_retains_hash_check(self):
        payload = b'synthetic checkpoint data'
        digest = sha256(payload).hexdigest()
        model = replace(BY_KEY['yolo'], minimum_bytes=len(payload), expected_sha256=digest)
        response = MagicMock()
        response.headers = {'Content-Length': str(len(payload))}
        response.iter_content.return_value = iter((payload,))
        quota_error = gdown.exceptions.FileURLRetrievalError('Too many users')
        with TemporaryDirectory() as folder:
            part = Path(folder) / 'synthetic.part'
            with patch('gdown.download', side_effect=quota_error), patch('requests.get') as get:
                get.return_value.__enter__.return_value = response
                source, received_digest = _receive_model(model, part, None)
                get.assert_called_once_with(YOLO_PUBLIC_RELEASE, stream=True, timeout=(30, 120))
                self.assertEqual((source, received_digest), (YOLO_PUBLIC_RELEASE, digest))
                self.assertEqual(part.read_bytes(), payload)
                response.iter_content.return_value = iter((payload,))
                with self.assertRaisesRegex(RuntimeError, 'checksum does not match'):
                    _receive_model(replace(model, expected_sha256='0' * 64), part, None)
