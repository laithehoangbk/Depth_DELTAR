import io
import subprocess
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
import urllib.error
import server
import system_monitor


class SystemMonitorTests(unittest.TestCase):
    def test_ping_validates_target_without_shell(self):
        with patch.object(system_monitor.subprocess,'run') as run:
            self.assertEqual(system_monitor.ping('1.1.1.1;reboot')['state'],'unavailable');run.assert_not_called()
        result=subprocess.CompletedProcess([],0,stdout='64 bytes: time=12.4 ms',stderr='')
        with patch.object(system_monitor.subprocess,'run',return_value=result) as run:
            self.assertEqual(system_monitor.ping('10.0.0.20')['rtt_ms'],12.4)
            self.assertNotIn('shell',run.call_args.kwargs)
        with patch.object(system_monitor.subprocess,'run',side_effect=FileNotFoundError):
            self.assertEqual(system_monitor.ping('10.0.0.20')['state'],'error')

    def test_system_page_and_invalid_wifi_posts(self):
        with server.app.test_client() as c,patch.object(server.urllib.request,'urlopen') as upstream:
            r=c.get('/system');self.assertEqual(r.status_code,200);self.assertIn(b'wifiPassword',r.data);r.close()
            self.assertEqual(c.get('/api/system').status_code,200)
            self.assertEqual(c.post('/api/system/wifi',json={},headers={'Origin':'https://foreign.invalid'}).status_code,403)
            self.assertEqual(c.post('/api/system/wifi',data='ssid=hello').status_code,400)
            self.assertEqual(c.post('/api/system/wifi',json={'x':'a'*3000}).status_code,400)
            self.assertEqual(c.post('/api/system/wifi',json=[]).status_code,400)
            upstream.assert_not_called()

    def test_sampling_keeps_failures_visible_and_bounds_history(self):
        m=system_monitor.SystemMonitor()
        replies={'/api/telemetry':{'fresh':True,'data':{'ip':'10.0.0.20','gateway':'10.0.0.1','cpu_percent':25,'uptime_s':10,'memory':{'total_kb':100,'used_kb':50}}},
                 '/api/camera':{'ready':False,'ip':'10.0.0.19'},'/api/wifi':{},'/api/status':{'state':'live'},'/api/ports':{'active_port':'/dev/ttyACM0'}}
        def ping(ip):return dict(state='down' if ip=='10.0.0.20' else 'up',target=ip,rtt_ms=None if ip=='10.0.0.20' else 2)
        with ThreadPoolExecutor(max_workers=5) as pool,patch.object(system_monitor,'fetch',side_effect=lambda path:replies[path]),patch.object(system_monitor,'ping',side_effect=ping),patch.object(m,'host',return_value={}):
            for _ in range(125):m.sample(pool)
            result=m.snapshot();data=result['data']
            self.assertEqual(len(result['history']),120)
            self.assertEqual(data['ping']['samples'],60)
            self.assertEqual(data['ping']['loss_percent'],100)
            self.assertEqual(data['gateway_ping']['state'],'up')
            self.assertEqual(data['tof']['state'],'live')
            self.assertFalse(data['camera']['ready'])
            replies['/api/telemetry']['data']['ip']='10.0.0.21';m.sample(pool)
            self.assertEqual(m.snapshot()['data']['ping']['samples'],1)
            self.assertTrue(any('IP mạch thay đổi' in e['message'] for e in m.snapshot()['events']))

    def test_wifi_proxy_propagates_success_and_failure(self):
        class Reply(io.BytesIO):status=202
        with server.app.test_client() as c:
            with patch.object(server.urllib.request,'urlopen',return_value=Reply(b'{"ok":true}')) as call:
                r=c.post('/api/system/wifi',json={'action':'reconnect'})
                self.assertEqual(r.status_code,202)
                self.assertTrue(call.call_args.args[0].full_url.endswith('/api/wifi'))
            with patch.object(server.urllib.request,'urlopen',side_effect=OSError('bridge down')):
                self.assertEqual(c.get('/api/system/wifi').status_code,503)
            error=urllib.error.HTTPError('http://local',400,'invalid',{},io.BytesIO(b'{"error":"no USB"}'))
            with patch.object(server.urllib.request,'urlopen',side_effect=error):
                self.assertEqual(c.post('/api/system/wifi',json={'action':'refresh'}).json['error'],'no USB')
