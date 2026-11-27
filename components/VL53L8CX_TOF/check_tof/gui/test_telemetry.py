import unittest
from unittest.mock import patch
import server
from telemetry import BoardTelemetry,parse,COMMANDS
from wifi import WifiControl

SAMPLE='''
__MON_BOOT__
11111111-1111-1111-1111-111111111111
__MON_UPTIME__
10.00 5.00
__MON_CPU__
cpu 30 0 20 40 10 0 0 0 0 0
__MON_MEM__
MemTotal: 40000 kB
MemAvailable: 10000 kB
Buffers: 2000 kB
Cached: 5000 kB
__MON_LOAD__
0.5 0.2 0.1 1/60 123
__MON_NET__
wlan0: 1000 10 0 2 0 0 0 0 2000 20 0 1 0 0 0 0
__MON_SIGNAL__
RSSI=-26
LINKSPEED=72
NOISE=9999
FREQUENCY=2412
__MON_IP__
inet 10.0.0.20/24
__MON_ROUTE__
default via 10.0.0.1 dev wlan0
__MON_TEMP__
67000
F,unrelated,frame
__MON_FREQ__
912000
__MON_SPACE__
Filesystem 1K-blocks Used Available Use% Mounted
/dev/UDISK 40000 30000 10000 75% /mnt/UDISK
__MON_CAMERA__
"width":1280
"height":720
"fps":15.0
"cpu_percent":16.0
"rss_kb":5000
"encode_ms":8.2
__MON_ERRORS__
[ 9.0] [TXRX_WRN] status=6
__MON_END__
'''


class TelemetryTests(unittest.TestCase):
    def test_open_serial_reprograms_baud_after_usb_reset(self):
        calls=[]
        settings=[0,0,0,0,0,0,[0]*32]
        with patch.object(server,'acquire_uart_lock',return_value=111),patch.object(server.os,'open',return_value=222),patch.object(server.fcntl,'flock'),patch.object(server.fcntl,'ioctl'),patch.object(server.termios,'tcgetattr',return_value=settings),patch.object(server.termios,'tcsetattr',side_effect=lambda fd,when,a:calls.append((a[4],a[5]))),patch.object(server.termios,'tcflush'),patch.object(server.time,'sleep'),patch.object(server,'_UART_LOCKS',{}):
            self.assertEqual(server.open_serial('/dev/fake'),222)
        self.assertEqual(calls,[(server.termios.B9600,server.termios.B9600),(server.termios.B115200,server.termios.B115200)])

    def test_parse_actual_style_and_missing_optional_fields(self):
        s=parse(SAMPLE)
        self.assertEqual(s['memory']['used_kb'],30000)
        self.assertEqual(s['wireless']['rssi_dbm'],-26)
        self.assertIsNone(s['wireless']['noise_dbm'])
        self.assertEqual(s['cpu_frequency_mhz'],912)
        self.assertEqual(s['camera']['detection']['encode_ms'],8.2)
        self.assertEqual(s['storage']['available_kb'],10000)
        self.assertEqual(s['ip'],'10.0.0.20')
        prefixed=parse(SAMPLE.replace('[ 9.0]', 'MONLOG:[ 9.0]'))
        self.assertEqual(prefixed['kernel_events'],s['kernel_events'])
        empty=parse(SAMPLE.replace('912000','').replace('67000',''))
        self.assertIsNone(empty['temperature_c'])
        self.assertIsNone(empty['cpu_frequency_mhz'])
        with self.assertRaises(ValueError):parse('shell is not responding')

    def test_cpu_rates_boot_reset_and_event_deduplication(self):
        t=BoardTelemetry()
        raw=[SAMPLE]
        def exchange(command):return raw[0] if '__MON_BOOT__' in command else ''
        t.service(exchange);self.assertIsNone(t.snapshot()['data']['cpu_percent'])
        raw[0]=SAMPLE.replace('10.00 5.00','15.00 6.00').replace('cpu 30 0 20 40 10 0 0 0 0 0','cpu 130 0 20 90 10 0 0 0 0 0').replace('wlan0: 1000','wlan0: 3000')
        t.next_poll=0;t.service(exchange)
        self.assertAlmostEqual(t.snapshot()['data']['cpu_percent'],66.7)
        self.assertEqual(t.snapshot()['data']['network']['rx_kbps'],3.2)
        self.assertEqual(len(t.snapshot()['events']),1)
        raw[0]=SAMPLE.replace('11111111','22222222');t.next_poll=0;t.service(exchange)
        self.assertIsNone(t.snapshot()['data']['cpu_percent'])
        self.assertTrue(any(x['kind']=='boot' for x in t.snapshot()['events']))

    def test_failure_restores_echo_and_keeps_tof_parsing(self):
        t=BoardTelemetry();worker=server.SerialWorker(None);hub=server.Hub();commands=[]
        frame=('F,1,'+','.join(['1000']*64)+',1000000,1\n').encode()
        def exchange(command):
            commands.append(command)
            if '__MON_BOOT__' in command:
                worker.feed(frame,control=True);raise TimeoutError('no shell reply')
            return ''
        with patch.object(server,'HUB',hub):t.service(exchange)
        self.assertEqual(hub.total_frames,1)
        self.assertIn('stty echo',commands[-1])
        self.assertIn('TimeoutError',t.snapshot()['error'])
        self.assertTrue(all(len(command)<400 for command in COMMANDS))

    def test_scan_results_arrive_after_delay_without_blocking_uart(self):
        w=WifiControl();w.submit({'action':'scan'});calls=[]
        def exchange(command):
            calls.append(command)
            if command.endswith('scan_results'):return 'aa:bb:cc:dd:ee:ff\t2412\t-30\t[WPA2]\tTest WiFi'
            if command.endswith('status'):return 'wpa_state=COMPLETED\nssid=test\n'
            return 'inet 10.0.0.20/24' if command.startswith('ip ') else 'OK'
        with patch('wifi.time.monotonic',return_value=10):w.service(exchange)
        self.assertFalse(any(x.endswith('scan_results') for x in calls))
        with patch('wifi.time.monotonic',return_value=14):w.service(exchange)
        self.assertEqual(w.snapshot()['networks'][0]['ssid'],'Test WiFi')
        self.assertEqual(w.scan_due,0)

    def test_reconnect_preserves_saved_credentials(self):
        w=WifiControl();w.submit({'action':'reconnect'});commands=[]
        def exchange(command):
            commands.append(command)
            return 'wpa_state=COMPLETED\nssid=test\n' if command.endswith('status') else 'inet 10.0.0.20/24' if command.startswith('ip ') else 'OK'
        w.service(exchange)
        self.assertTrue(any(x.endswith('reassociate') for x in commands))
        self.assertFalse(any('WF_PSK' in x or 'reconfigure' in x for x in commands))
        self.assertEqual(w.snapshot()['state'],'connected')
