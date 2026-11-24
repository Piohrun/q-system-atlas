from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from examples.ipc_rate.measure import expected, check_stream
from examples.ipc_rate.verify import HERE, verify


class IpcRateEvidenceTests(unittest.TestCase):
    def test_recorded_measurements_and_control_outcomes(self):
        data=json.loads((HERE/"observed/measurements.json").read_bytes())
        directory=HERE/"observed/streams"
        got=verify(data,directory)
        self.assertEqual((got["runs"],got["attempts_per_run"]),(18,271))
        self.assertEqual(expected(17)[1][-2:],[17,-17])
        for field in ("acks_sha256","server_unique_keys","unmatched_retained_sends","achieved_attempts_per_second"):
            changed=deepcopy(data)
            changed["runs"][0][field]="wrong"
            with self.assertRaises(ValueError):
                verify(changed,directory)
        changed=deepcopy(data)
        changed["runs"].reverse()
        with self.assertRaisesRegex(ValueError,"schedule"):
            verify(changed,directory)

    def test_stream_counter_and_correlation_cannot_replace_independent_checks(self):
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"sender.jsonl"
            original=(HERE/"observed/streams/capped/sender.jsonl").read_text().splitlines()
            for i, key, value in ((0,"correlation","wrong"),(-1,"dropped",0)):
                rows=list(original)
                changed=json.loads(rows[i])
                changed[key]=value
                rows[i]=json.dumps(changed)
                path.write_text("\n".join(rows)+"\n")
                with self.assertRaises(ValueError):
                    check_stream(path,"sender",271,32)
            with self.assertRaisesRegex(ValueError,"control"):
                check_stream(path,"sender",271,None)


if __name__=="__main__":
    unittest.main()
