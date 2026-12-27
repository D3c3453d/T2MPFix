#!/usr/bin/env python3
"""relay.py's reading of a run, on packets and telemetry made up here (no game, no relay)."""
import os, sys, tempfile, unittest
os.environ.setdefault('T2_TEST_DIR', '/nonexistent')
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import relay


def data(seq, ack, reliable=False, retry=False, got=0, dropped=0):
    ctl = (1 if retry else 0) | (0x10 if got else 0) | (0x40 if dropped else 0)
    b = bytes([0x3d | (2 if reliable else 0), ctl, seq & 255, ack & 255])
    return (b + (got.to_bytes(4, 'little') if got else b'') + (dropped.to_bytes(4, 'little') if dropped else b'') + b'\x4c\x02\xeb\x03' * 6).hex()


def sack(nseq, ack, got=0, dropped=0):
    b = bytes([0x80, 6, 1 | (2 if got else 0) | (8 if dropped else 0), 0, nseq & 255, ack & 255, 0, 0, 1, 2, 3, 4])
    return (b + (got.to_bytes(4, 'little') if got else b'') + (dropped.to_bytes(4, 'little') if dropped else b'')).hex()


def up(t, h, fate='pass', d=60):
    return (t, 'U', fate, t + d if fate == 'pass' else -1, len(h) // 2, h)


def down(t, h, d=60):
    return (t, 'D', 'pass', t + d, len(h) // 2, h)


class Packets(unittest.TestCase):
    def test_real_packets(self):      # from a run: the lost packet's neighbours
        p = relay.parse_packet('3d0083a24c02eb037101a5349942f7ca')
        self.assertEqual((p['data'], p['reliable'], p['seq'], p['ack']), (True, False, 0x83, 0xa2))
        p = relay.parse_packet('80060300a38300000000000001000000')          # 131 is missing, 132 came
        self.assertEqual((p['data'], p['ack'], p['got'], p['dropped']), (False, 131, [132], []))
        p = relay.parse_packet('8006090085a600000000000002000000')          # next seq 133: 131 won't come
        self.assertEqual((p['ack'], p['got'], p['dropped']), (166, [], [131]))

    def test_masks_in_a_data_packet(self):
        p = relay.parse_packet(data(10, 20, True, True, got=0b101, dropped=0b10))
        self.assertEqual((p['reliable'], p['retry'], p['got'], p['dropped']), (True, True, [21, 23], [8]))
        self.assertEqual(relay.parse_packet(data(1, 255, got=1))['got'], [0])       # the numbers wrap at 256
        one = '01000000'
        self.assertEqual(relay.parse_packet('3d600a14' + one + one)['got'], [53])                # flags 0x20: its second word alone, then 0x40
        self.assertEqual(relay.parse_packet('3d600a14' + one + one)['dropped'], [9])
        self.assertEqual(relay.parse_packet('3d800a14' + one)['dropped'], [(10 - 33) & 255])     # flags 0x80

    def test_connect_and_keepalive_packets_acknowledge_nothing(self):
        for h in ('8801000006000100342fefd0ecdf3900', '000271a501d7', '80'):
            self.assertIsNone(relay.parse_packet(h)['ack'])


class Window(unittest.TestCase):
    def test_loss_stalls_until_given_up(self):
        packets = [up(0, data(1, 0)), up(50, data(2, 0), 'lost'), up(100, data(3, 0)), down(60, sack(0, 2)),
                   down(160, sack(0, 2, got=1)), up(550, sack(4, 0, dropped=0b10)), up(560, data(4, 0)), down(620, sack(0, 5))]
        spans, acked, repaired = relay.window_and_repair(packets)
        self.assertEqual(spans, [(0, 1), (50, 2), (100, 3), (560, 3)])
        self.assertEqual([ms for _, ms in acked], [120, 120, 120])         # not the lost one
        self.assertEqual(repaired, [(50, False, 'give up', 500)])

    def test_an_ack_counts_when_the_relay_lets_it_out(self):
        spans, _, _ = relay.window_and_repair([up(0, data(1, 0)), down(10, sack(0, 2)), up(69, data(2, 0)), up(71, data(3, 0))])
        self.assertEqual([s for _, s in spans], [1, 2, 2])
        spans, _, _ = relay.window_and_repair([up(0, data(1, 0)), down(10, sack(0, 2)), down(11, sack(0, 1)), up(80, data(2, 0))])
        self.assertEqual([s for _, s in spans], [1, 1])                     # an older acknowledgement takes nothing back

    def test_a_guaranteed_one_is_repeated_and_isnt_a_new_packet(self):
        spans, _, repaired = relay.window_and_repair([up(0, data(1, 0, True), 'lone'), up(460, data(1, 0, True, retry=True))])
        self.assertEqual((len(spans), repaired), (1, [(0, True, 'repeat', 460)]))


    def test_only_what_reaches_the_client_acknowledges(self):
        lost_ack = (10, 'D', 'lost', -1, 12, sack(0, 2))
        spans, acked, _ = relay.window_and_repair([up(0, data(1, 0)), lost_ack, up(100, data(2, 0))])
        self.assertEqual((spans, acked), ([(0, 1), (100, 2)], []))


    def test_link_fixes_copies(self):
        a, b = data(1, 0), data(2, 0)
        packets = [up(0, a, 'lone'), up(20, a, 'lost'), up(50, b), up(60, a), up(70, b), up(110, b, 'lost'), up(120, a), down(125, sack(0, 3))]
        self.assertEqual(relay.copies_of(packets), {1, 3, 4, 5, 6})
        spans, acked, repaired = relay.window_and_repair(packets)
        self.assertEqual((spans, repaired), ([(0, 1), (50, 2)], [(0, False, 'copy', 60)]))       # the first copy that got through
        self.assertEqual(acked, [(185, 135)])                                                   # from the packet's own send, not a copy's
        later = [up(0, a), up(relay.COPY_WITHIN + 1, a), down(500, a)]                           # the same number again, and the other side's
        self.assertEqual(relay.copies_of(later), set())
        self.assertEqual(relay.copies_of([up(0, sack(0, 3)), up(20, sack(0, 3))]), set())        # only data packets


class Read(unittest.TestCase):
    def run_of(self, packets, sent, here, ctls=((1000, '[delay, 60] [lone, 5000]'), (41000, '[quit, 1]'))):
        with tempfile.TemporaryDirectory() as d:
            with open(f'{d}/relay.csv', 'w') as f:
                f.write('# relay port 5298 -> 5198\n')
                lines = [(p[0], ','.join(map(str, p))) for p in packets] + [(t, f'# ctl {t:.3f} {c}') for t, c in ctls]
                f.write('\n'.join(l for _, l in sorted(lines)) + '\n# end\n')
            for lane, letter, rows in (('client1', 'S', sent), ('host', 'H', here)):
                with open(f'{d}/{lane}_tel.csv', 'w') as f:
                    f.write('M,0.000,0,x\n' + ''.join(f'{letter},{t:.3f},0,5,{s},0\n' for t, s in rows))
            out = relay.read(d, slices=True)
            with open(f'{d}/phase1_host_tel.csv') as f:
                return out, f.read()

    def test_a_lone_loss(self):
        times = [50 * i for i in range(840)]
        lost = 20000
        packets = [up(t, data(i, 0), 'lone' if t == lost else 'pass') for i, t in enumerate(times)]
        sent = [(t, i & 0xffff) for i, t in enumerate(times)]
        here = [(t + 60, i) for i, t in enumerate(times) if not lost <= t < lost + 500]
        (r,), host = self.run_of(packets, sent, here)
        self.assertEqual((r['ctl'], r['seconds'], r['hb_per_s']), ('delay=60 lone=5000', 40, 20.0))
        self.assertEqual(r['deliver_ms'], {'n': 640, 'p50': 60, 'p95': 60, 'max': 560})
        self.assertEqual(r['hb_gap_ms']['max'], 550)
        self.assertEqual(r['after_loss_ms'], {'n': 1, 'p50': 560, 'p95': 560, 'max': 560})
        self.assertEqual(r['fresh_ms'], {'n': 1, 'p50': 560, 'p95': 560, 'max': 560})
        self.assertTrue(host.startswith('H,5000.') or host.startswith('H,5010.'), host[:20])

    def test_old_heartbeats_after_a_hold_are_not_fresh(self):
        times = [50 * i for i in range(840)]
        # lost at 20000; from 20560 on the host gets heartbeats 400 ms late, from 21000 on as usual; a jittered older one comes in between
        here = [(t + 60, i) for i, t in enumerate(times) if t < 20000 or t >= 21000] + [(20090, 399), (20560, 403), (20800, 408)]
        (r,), _ = self.run_of([up(t, data(i, 0), 'lone' if t == 20000 else 'pass') for i, t in enumerate(times)],
                              [(t, i) for i, t in enumerate(times)], sorted(here))
        self.assertEqual((r['after_loss_ms']['max'], r['fresh_ms']['max']), (560, 1060))

    def test_link_fixes_copies_are_counted_apart(self):
        times, packets = [50 * i for i in range(840)], []
        for i, t in enumerate(times):
            packets += [up(t, data(i, 0), 'lone' if i == 400 else 'pass')] + [up(t + d, data(i, 0)) for d in (20, 60, 120)]
        (r,), _ = self.run_of(sorted(packets), [(t, i) for i, t in enumerate(times)], [(t + 60 + 20 * (i == 400), i) for i, t in enumerate(times)])
        self.assertEqual((r['packets_per_s'], r['copies_per_s'], r['copy_ms'], r['repeat_ms']['n']),
                         (20.0, 60.0, {'n': 1, 'p50': 20, 'p95': 20, 'max': 20}, 0))
        self.assertEqual((r['lost_pct'], r['after_loss_ms']['n']), (0.1, 1))

    def test_copies_are_timed_from_the_packet_itself(self):
        h = data(1, 0)
        self.assertEqual(relay.copies_of([up(0, h), up(120, h), up(240, h)]), {1})
        self.assertEqual(relay.copies_of([up(0, h), up(229, h), up(460, h)]), {1})
        again = data(1, 0, True, retry=True)
        self.assertEqual(relay.copies_of([up(0, again), up(149, again), up(300, again)]), {1})       # DirectPlay's second repeat

    def test_a_rest_is_no_gap(self):
        for rest in (6, 40):                                    # 300 ms, 2 s
            times = [50 * i for i in range(840) if not 300 <= i < 300 + rest]
            (r,), _ = self.run_of([up(t, data(i, 0)) for i, t in enumerate(times)], [(t, i) for i, t in enumerate(times)],
                                  [(t + 60, i) for i, t in enumerate(times)])
            self.assertEqual(r['hb_gap_ms']['max'], 50)

    def test_the_link_delay_moves_a_rest(self):
        # the client rests 15000..15300; at 150 ms the host sees that rest at 15150..15450, and a real hold at 14600..15050
        times = [50 * i for i in range(840) if not 300 < i < 306]
        here = [(t + 150, i) for i, t in enumerate(times) if not 14450 < t < 14900]
        (r,), _ = self.run_of([up(t, data(i, 0), d=150) for i, t in enumerate(times)], [(t, i) for i, t in enumerate(times)], here,
                              ((1000, '[delay, 150]'), (41000, '[quit, 1]')))
        self.assertEqual(r['hb_gap_ms']['max'], 450)

    def test_only_the_clients_packets_count(self):
        times = [50 * i for i in range(840)]
        host = [(t + 1, 'D', 'lost' if i % 2 else 'pass', t + 61 if not i % 2 else -1, 28, data(i, 0)) for i, t in enumerate(times)]
        (r,), _ = self.run_of([up(t, data(i, 0)) for i, t in enumerate(times)] + host, [(t, i) for i, t in enumerate(times)],
                              [(t + 60, i) for i, t in enumerate(times)])
        self.assertEqual((r['packets_per_s'], r['lost_pct'], r['after_loss_ms']['n']), (20.0, 0.0, 0))

    def test_a_full_line_is_counted_apart_from_random_loss(self):
        times = [50 * i for i in range(840)]
        fate = lambda i: 'full' if i % 10 == 0 else 'lost' if i % 20 == 5 else 'pass'
        ups = [up(t, data(i, 0), fate(i)) for i, t in enumerate(times)]
        downs = [(t + 1, 'D', 'full' if i % 4 == 0 else 'pass', -1 if i % 4 == 0 else t + 61, 28, data(i, 0)) for i, t in enumerate(times)]
        (r,), _ = self.run_of(ups + downs, [(t, i) for i, t in enumerate(times)], [(t + 60, i) for i, t in enumerate(times) if fate(i) == 'pass'],
                              ((1000, '[delay, 60] [rate, 4000]'), (41000, '[quit, 1]')))
        self.assertEqual((r['full_pct'], r['lost_pct']), ({'U': 10.0, 'D': 25.0}, 5.0))
        self.assertEqual(r['kb_per_s'], {'U': round(20 * (len(data(0, 0)) // 2 + 28) / 1000, 2), 'D': 1.12})      # offered to the line, 28 bytes of headers each
        self.assertEqual(r['after_loss_ms']['n'], 72 + 36)                      # both kinds hold the heartbeats

    def test_repeats_and_give_ups_apart(self):
        times = [50 * i for i in range(840)]
        packets = [up(t, data(i, 0, i == 400), 'lone' if i in (400, 600) else 'pass') for i, t in enumerate(times)]
        packets += [up(20460, data(400, 0, True, retry=True)), up(30510, sack(611, 0, dropped=1 << 10))]
        (r,), _ = self.run_of(packets, [(t, i) for i, t in enumerate(times)], [(t + 60, i) for i, t in enumerate(times)])
        self.assertEqual((r['repeat_ms']['max'], r['give_up_ms']['max']), (460, 510))

    def test_seq_wraps(self):
        times = [50 * i for i in range(840)]
        (r,), _ = self.run_of([up(t, data(i, 0)) for i, t in enumerate(times)], [(t, (65400 + i) & 0xffff) for i, t in enumerate(times)],
                              [(t + 60, (65400 + i) & 0xffff) for i, t in enumerate(times) if i != 135])        # 65535 comes with 0
        self.assertEqual((r['deliver_ms']['n'], r['deliver_ms']['max']), (640, 110))


class ReadNetsim(unittest.TestCase):
    def test_the_same_figures_from_a_netsim_run(self):
        times = [50 * i for i in range(840)]
        with tempfile.TemporaryDirectory() as d:
            def tel(lane, letter, rows, more=''):
                with open(f'{d}/{lane}_tel.csv', 'w') as f:
                    f.write(''.join(f'{letter},{t:.3f},0,5,{s},0\n' for t, s in rows) + more)
            tel('client1', 'S', [(20005 if i == 401 else t, i) for i, t in enumerate(times)])
            here = [(t + 60, i) for i, t in enumerate(times) if t < 20000 or t >= 21000] + [(20560, 401), (20800, 408)]
            # the netsim gets a heartbeat 13 ms after its send, so the packet with seq 400 is lost at 20013; 401 is sent 5 ms after 400
            tel('host', 'H', sorted(here), 'P,20013.000,0,7,2000\nP,500.000,0,7,9\n'        # the second one before the first 4 s are over
                + ''.join(f'D,{t + 60:.3f},0,5,{i},delivered,terse,0,47.000,0010\n' for i, t in enumerate(times[:300])))
            with open(f'{d}/host_T2MPFix.log', 'w') as f:
                f.write('[ 1.0] netsim: delay 60 ms, jitter +-0 ms, loss 0%, seed 1, in order, one lost every 5000 ms\n')
            (r,) = relay.read(d)
        self.assertEqual(r['ctl'], 'netsim: delay 60 ms, jitter +-0 ms, loss 0%, seed 1, in order, one lost every 5000 ms')
        self.assertEqual((r['seconds'], r['hb_per_s'], r['deliver_ms']['p50']), (42, 20.0, 60))
        self.assertEqual((r['after_loss_ms']['n'], r['after_loss_ms']['max'], r['fresh_ms']['max']), (1, 547, 1047))
        self.assertEqual(r['hb_gap_ms']['max'], 550)

    def test_no_netsim_line_is_no_run(self):
        with tempfile.TemporaryDirectory() as d:
            for name in ('client1_tel.csv', 'host_tel.csv', 'host_T2MPFix.log'):
                open(f'{d}/{name}', 'w').close()
            self.assertRaises(SystemExit, relay.read, d)


class Problems(unittest.TestCase):
    PLAN = [(20, 'delay=60'), (20, 'delay=60 lone=5000')]

    def text(self, fate='lone', ctls=('[delay, 60]', '[delay, 60] [lone, 5000]', '[quit, 1]'), end='# end', n=60):
        lines, t = ['# relay port 5298 -> 5198'], 0
        for i in range(len(ctls) + 1):
            lines += [f'{t + k},U,pass,{t + k},8,3f020000' for k in range(n)]
            if i == 2:
                lines.append(f'{t},U,{fate},-1,8,3f020000')
            t += 1000
            if i < len(ctls):
                lines.append(f'# ctl {t}.000 {ctls[i]}')
        return '\n'.join(lines + [end]) + '\n'

    def test_a_good_run(self):
        self.assertEqual(relay.problems(self.text(), self.PLAN), [])
        self.assertEqual(relay.problems(self.text(), [(20, 'delay=0')] + self.PLAN), [])        # a first phase that changes nothing

    def test_a_dead_relay_a_missing_phase_no_drops_no_packets(self):
        for text, words in ((self.text(end='1,U,pass,1,8,3f'), 'did not end'), (self.text(n=5), 'fewer than 100'),
                            (self.text(fate='pass'), 'dropped nothing'), (self.text(ctls=('[delay, 60]', '[quit, 1]')), 'never began'), ('', 'did not end')):
            self.assertTrue(any(words in b for b in relay.problems(text, self.PLAN)), (words, relay.problems(text, self.PLAN)))


    def limited(self, out=lambda t, n: t + 60 + (n + 28) / 4, fate='full', ctl='[delay, 60] [rate, 4000] [on, 1]'):
        lines = ['# relay port 5298 -> 5198', '# ctl 0.000 ' + ctl]
        lines += [f'{t},U,pass,{out(t, 100):.3f},100,3f020000' for t in range(0, 6000, 50)] + [f'6000,U,{fate},-1,100,3f020000']
        return '\n'.join(lines + ['# ctl 7000.000 [quit, 1]', '# end']) + '\n'

    def test_a_limit_shows_in_every_packet(self):
        plan = [(20, 'delay=60 rate=4000 on=1')]
        self.assertEqual(relay.problems(self.limited(), plan), [])
        self.assertEqual(relay.problems(self.limited(fate='pass'), plan)[:1], ['phase "delay=60 rate=4000 on=1": the line let a packet through too early'])  # out = -1
        self.assertEqual(relay.problems(self.limited(out=lambda t, n: t + 60), plan), ['phase "delay=60 rate=4000 on=1": the line let a packet through too early'])
        self.assertEqual(relay.problems(self.limited(out=lambda t, n: t + 55 + (n + 28) / 4, ctl='[delay, 60] [jitter, 5] [rateup, 4000]'),
                                        [(20, 'delay=60 jitter=5 rateup=4000')]), [])
        self.assertEqual(relay.problems(self.limited(out=lambda t, n: t + 60, ctl='[delay, 60] [ratedown, 4000]'), [(20, 'delay=60 ratedown=4000')]), [])  # the other way is free

    def test_a_full_line_is_no_random_loss(self):
        for fate, bad in (('full', ['phase "delay=60 rate=4000 loss=2" dropped nothing']), ('lost', [])):
            self.assertEqual(relay.problems(self.limited(fate=fate, ctl='[delay, 60] [rate, 4000] [loss, 2]'), [(20, 'delay=60 rate=4000 loss=2')]), bad)


EARLY = 'the line let a packet through too early'


class Limit(unittest.TestCase):
    def one_way(self, way, ctl, out):
        lines = ['# relay port 5298 -> 5198', '# ctl 0.000 ' + ' '.join(f'[{k}, {v}]' for k, v in (w.split('=') for w in ctl.split()))]
        lines += [f'{t},{way},pass,{t + out:.3f},100,3f020000' for t in range(0, 6000, 50)]
        return relay.problems('\n'.join(lines + ['# ctl 7000.000 [quit, 1]', '# end']) + '\n', [(20, ctl)])

    def test_each_way_has_its_own_rate(self):          # 100 + 28 bytes: 32 ms at 4000 bytes/s, 64 at 2000
        for way, ctl, least in (('U', 'delay=60 rate=4000 rateup=2000', 64), ('D', 'delay=60 rate=4000 ratedown=2000', 64), ('D', 'delay=60 rate=4000', 32),
                                ('U', 'delay=60 rate=4000 ratedown=2000', 32), ('D', 'delay=60 rate=4000 rateup=2000', 32)):
            self.assertEqual(self.one_way(way, ctl, 60 + least), [], (way, ctl))
            self.assertEqual(self.one_way(way, ctl, 60 + least - 2), [f'phase "{ctl}": {EARLY}'], (way, ctl))

    def test_a_millisecond_of_slack_and_the_headers(self):
        self.assertEqual(self.one_way('U', 'delay=60 rate=4000', 91.5), [])
        self.assertEqual(self.one_way('U', 'delay=60 rate=4000', 90), [f'phase "delay=60 rate=4000": {EARLY}'])   # 7 ms of the 32 are the headers'


class Shares(unittest.TestCase):
    def test_full_pct_is_of_that_ways_own_packets(self):
        times = [50 * i for i in range(840)]
        downs = [(t + 1, 'D', 'full' if i % 8 == 0 else 'pass', -1 if i % 8 == 0 else t + 61, 28, data(i, 0)) for i, t in enumerate(times) if i % 2 == 0]
        (r,), _ = Read().run_of([up(t, data(i, 0)) for i, t in enumerate(times)] + downs, [(t, i) for i, t in enumerate(times)],
                                           [(t + 60, i) for i, t in enumerate(times)], ((1000, '[delay, 60] [rate, 4000]'), (41000, '[quit, 1]')))
        self.assertEqual(r['full_pct'], {'U': 0.0, 'D': 25.0})


class Line(unittest.TestCase):
    def run_of(self, ctl, every, bg=None):
        lines = ['# relay port 5298 -> 5198', '# ctl 0.000 ' + ' '.join(f'[{k}, {v}]' for k, v in (w.split('=') for w in ctl.split()))]
        for t in range(0, 20000, every):
            lines += [f'{t},U,pass,{t + 1000},100,3f020000'] + ([f'# bg {t} U {bg * t // 1000} 0 D {40 * t // 1000} 0'] if bg is not None and t % 1000 == 0 else [])
        return relay.problems('\n'.join(lines + ['# ctl 21000.000 [quit, 1]', '# end']) + '\n', [(20, ctl)])

    def test_no_more_goes_through_than_the_line_holds(self):
        self.assertEqual(self.run_of('delay=60 rate=2000', 80), [])                     # 1600 bytes/s
        self.assertEqual(self.run_of('delay=60 rate=2000', 50), ['phase "delay=60 rate=2000": more went through than the line holds (U)'])

    def test_the_other_traffic_ran(self):
        self.assertEqual(self.run_of('delay=60 rate=64000 bg=48000', 100, 40), [])      # 40 packets of 1200 bytes per second
        missing = lambda *ways: [f'phase "delay=60 rate=64000 bg=48000": the other traffic was missing ({w})' for w in ways]
        self.assertEqual(self.run_of('delay=60 rate=64000 bg=48000', 100, 30), missing('U'))
        self.assertEqual(self.run_of('delay=60 rate=64000 bg=48000', 100), missing('U', 'D'))

    def test_the_lobby_has_the_first_phases_link(self):
        self.assertEqual(relay.lobby_ctl([(20, 'delay=30 jitter=5 rate=4000 loss=2'), (20, 'delay=60')]), 'delay=30 jitter=5 lobby=1')
        self.assertEqual(relay.lobby_ctl([(20, 'loss=2')]), 'lobby=1')


class Files(unittest.TestCase):
    def test_the_lanes_address_comes_back(self):
        with tempfile.TemporaryDirectory() as d:
            self.addCleanup(setattr, relay.lanes, 'TEST', relay.lanes.TEST)
            relay.lanes.TEST = d
            os.mkdir(f'{d}/client1')
            texts = {f'{d}/client1/dark_net.cfg': b'a\r\nhostaddr_default 127.0.0.1\r\nb\r\n', f'{d}/client1/cam.cfg': b'x 1\r\n'}
            relay.write_files(texts)
            old = relay.join_address('10.0.0.7')
            with open(f'{d}/client1/dark_net.cfg', 'rb') as f:
                self.assertEqual(f.read(), b'a\r\nhostaddr_default 10.0.0.7\r\nb\r\n')
            self.assertEqual(old, texts)
            relay.write_files(texts)
            write, calls = relay.write_files, []
            self.addCleanup(setattr, relay, 'write_files', write)
            def fails_once(files):
                calls.append(files)
                if len(calls) == 1:
                    raise OSError('disk')
                write(files)
            relay.write_files = fails_once
            self.assertRaises(OSError, relay.join_address, '10.0.0.7')
            self.assertEqual(calls[1:], [texts])                             # the old ones again
            relay.write_files = write
            relay.write_files({f'{d}/client1/dark_net.cfg': b'nothing\r\n'})
            self.assertRaises(ValueError, relay.join_address, '10.0.0.7')
            os.remove(f'{d}/client1/cam.cfg')
            relay.write_files({f'{d}/client1/dark_net.cfg': texts[f'{d}/client1/dark_net.cfg']})
            self.assertRaises(OSError, relay.join_address, '10.0.0.7')          # nothing written before all could be read
            with open(f'{d}/client1/dark_net.cfg', 'rb') as f:
                self.assertIn(b'127.0.0.1', f.read())


if __name__ == '__main__':
    unittest.main()
