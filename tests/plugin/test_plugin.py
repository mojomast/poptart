import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location('poptart_test_bridge',ROOT/'integration/hermes/bridge.py')
bridge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bridge)

class PluginTests(unittest.TestCase):
    def test_sdk_registration(self):
        import sys
        from hermes_sdk.testing import TestHost

        package = ROOT / 'integration' / 'hermes'
        spec = importlib.util.spec_from_file_location(
            'poptart_sdk_test', package / '__init__.py',
            submodule_search_locations=[str(package)])
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        self.assertFalse(hasattr(module, 'register'))
        self.assertEqual([tool.name for tool in module.plugin.tools], ['poptart_studio'])
        self.assertEqual(module.plugin.tools[0].toolset, 'poptart')
        self.assertEqual([item.name for item in module.plugin.extensions], ['strudel-studio'])
        with TestHost(module.plugin) as host:
            result = json.loads(host.call_tool('poptart_studio', {}))
        self.assertEqual(result['code'], 'VALIDATION_ERROR')

    def test_strict_validation_before_network(self):
        invalid = [None,{}, {'op':'create','input':{'title':'x','code':'silence','tempo':float('nan'),'sections':[]}}, {'op':'delete','input':{}},{'op':'list','input':{'extra':1}},
                   {'op':'get','input':{'trackId':'../bad'}}, {'op':'snapshot','input':{'trackId':'abc','expectedRevision':True}},
                   {'op':'update','input':{'trackId':'abc','expectedRevision':1,'changes':{}}},
                   {'op':'create','input':{'title':'x','code':'silence','tempo':120,'sections':[{'id':'a','name':'a','code':'','extra':1}]}},
                   {'op':'list','input':{},'extra':1}]
        with patch.object(bridge,'connection',side_effect=AssertionError('network called')):
            for args in invalid:
                self.assertEqual(json.loads(bridge.invoke(args))['code'],'VALIDATION_ERROR',args)

    def test_all_operation_inputs(self):
        from jsonschema import Draft202012Validator
        fields = dict(title='test',code='silence',tempo=120,sections=[])
        cases = dict(list={},get={'trackId':'a'},create=fields,update={'trackId':'a','expectedRevision':1,'changes':{'code':'x'}},
            snapshot={'trackId':'a','expectedRevision':1},snapshots={'trackId':'a'},restore={'trackId':'a','snapshotId':'b','expectedRevision':1},
            analyze={'trackId':'a'},export={'trackId':'a'},sections={'trackId':'a'},update_section={'trackId':'a','expectedRevision':1,'sectionId':'b','section':{'name':'a','code':'x'}})
        for op,inp in cases.items(): Draft202012Validator(bridge.INPUTS[op]).validate(inp)
        self.assertEqual(set(cases),set(bridge.OPS))

    def test_existing_service_is_never_auto_restarted(self):
        with tempfile.TemporaryDirectory() as d, patch.object(bridge,'data_dir',return_value=Path(d)):
            (Path(d)/'service.json').write_text('{"port":12345}')
            with patch.object(bridge,'_request',side_effect=ConnectionError), patch.object(bridge.subprocess,'Popen') as spawn:
                result=json.loads(bridge.invoke({'op':'list','input':{}}))
                self.assertEqual(result['code'],'SERVICE_UNAVAILABLE')
                spawn.assert_not_called()

    def test_real_sidecar_workflow(self):
        with tempfile.TemporaryDirectory() as d, patch.object(bridge,'data_dir',return_value=Path(d)):
            def call(op, **inp): return json.loads(bridge.invoke({'op':op,'input':inp}))
            self.assertEqual(call('list')['data'],[])
            state=json.loads((Path(d)/'service.json').read_text())
            try:
                self.assertEqual((Path(d)/'service.token').stat().st_mode & 0o777,0o600)
                made=call('create',title='Hermes test',code='s("bd*4")',tempo=120,sections=[])
                self.assertTrue(made['ok'],made); track=made['data']; tid=track['id']
                snap=call('snapshot',trackId=tid,expectedRevision=1)['data']
                self.assertTrue(call('update',trackId=tid,expectedRevision=1,changes={'title':'Revised'})['ok'])
                self.assertEqual(call('update',trackId=tid,expectedRevision=1,changes={'title':'Stale'})['code'],'CONFLICT')
                self.assertEqual(call('restore',trackId=tid,snapshotId=snap['id'],expectedRevision=2)['data']['revision'],3)
                self.assertEqual(call('get',trackId=tid)['data']['title'],'Hermes test')
                self.assertEqual(call('analyze',trackId=tid)['data']['audio'],None)
                self.assertEqual(call('export',trackId=tid)['data']['code'],track['code'])
                self.assertEqual(call('snapshots',trackId=tid)['data'][0]['id'],snap['id'])
                # Public assets work for opaque guests; API does not.
                import urllib.request, urllib.error
                url=f"http://127.0.0.1:{state['port']}"
                # Hermes serves the guest over its authenticated bootstrap, not sidecar HTTP.
                with self.assertRaises(urllib.error.HTTPError) as missing:
                    urllib.request.urlopen(url+'/player')
                self.assertEqual(missing.exception.code,404)
                with urllib.request.urlopen(url+'/assets/../service.token') as r: self.fail('Traversal allowed')
            except urllib.error.HTTPError as e:
                self.assertEqual(e.code,404)
            finally:
                # Test fixture process only: not a host service restart.
                import os, signal
                os.kill(state['pid'],signal.SIGTERM)

if __name__ == '__main__': unittest.main()
