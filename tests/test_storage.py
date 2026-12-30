import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from storage import write_json
from errors import BridgeError

class StorageTests(unittest.TestCase):
    def test_short_windows_replace_lock_uses_same_bytes_and_leaves_no_temporary_file(self):
        root=Path(__file__).resolve().parents[1]/'private'
        with tempfile.TemporaryDirectory(dir=root) as d:
            target=Path(d)/'state.json';original=Path.replace;calls=[]
            def replace(path,destination):
                calls.append(path)
                if len(calls)<3:raise PermissionError('synthetic sharing violation')
                return original(path,destination)
            with patch.object(Path,'replace',replace),patch('storage.time.sleep'):
                write_json(target,{'sent':20})
            self.assertEqual(json.loads(target.read_text('utf-8')),{'sent':20})
            self.assertEqual(len(set(calls)),1)
            self.assertEqual(list(Path(d).iterdir()),[target])

    def test_persistent_disk_failure_is_bounded_and_keeps_old_record(self):
        root=Path(__file__).resolve().parents[1]/'private'
        with tempfile.TemporaryDirectory(dir=root) as d:
            target=Path(d)/'state.json';write_json(target,{'old':True})
            with patch.object(Path,'replace',side_effect=PermissionError('synthetic denied')) as replace,patch('storage.time.sleep'):
                with self.assertRaises(BridgeError) as caught:write_json(target,{'new':True})
            self.assertEqual(replace.call_count,5)
            self.assertEqual(caught.exception.code,'STORAGE_WRITE_FAILED')
            self.assertEqual(json.loads(target.read_text('utf-8')),{'old':True})
            self.assertEqual(list(Path(d).iterdir()),[target])
