"""Migration regression checks; all executions use fake hardware, never the SDK."""
import ast
import builtins
import contextlib
import io
import json
import re
import types
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / 'curriculum_format/unit2_migration'
LESSONS = SOURCE / 'courses/robotics-with-python/units/using-your-car/lessons'
EXPECTED = {'using-your-car': 7, 'driving-and-steering': 11, 'navigate-a-track': 2}


def document(name):
    return json.loads((LESSONS / f'{name}.json').read_text(encoding='utf-8'))


def editors(name):
    return {b['id']: b['source'] for b in document(name)['blocks'] if b['type'] == 'python'}


class Simulation:
    """Record commands and inject failures without importing robot modules."""
    def __init__(self, failure=None):
        self.events = []
        self.failure = failure
        self.instances = []
        sim = self

        class Car:
            def __init__(self):
                self.closed = False
                self.moving = False
                sim.instances.append(self)
                sim.events.append(('create',))

            def _record(self, name, *args):
                if self.closed:
                    raise AssertionError('Command after close')
                sim.events.append((name, *args))
                if sim.failure == name:
                    raise RuntimeError('simulated ' + name + ' failure')

            def battery_voltage(self):
                self._record('battery_voltage')
                return 7.4

            def distance(self):
                self._record('distance')
                return 32.5

            def forward(self, speed):
                self._record('forward', speed)
                self.moving = True

            def backward(self, speed):
                if self.moving:
                    raise AssertionError('Reverse without stopping')
                self._record('backward', speed)
                self.moving = True

            def stop(self):
                self._record('stop')
                self.moving = False

            def center(self):
                self._record('center')

            def left(self, angle):
                self._record('left', angle)

            def right(self, angle):
                self._record('right', angle)

            def close(self):
                self._record('close')
                self.closed = True
                self.moving = False

        self.Car = Car
        def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
            if name == 'betabox_robotics':
                return types.SimpleNamespace(BetaboxCar=Car)
            if name == 'time':
                return types.SimpleNamespace(sleep=lambda seconds: sim.events.append(('sleep', seconds)))
            raise AssertionError(f'Unexpected import in simulation: {name}')
        self.namespace = {'__builtins__': dict(vars(builtins), __import__=fake_import)}

    def run(self, source):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            exec(compile(source, '<unit2-preview>', 'exec'), self.namespace)
        return output.getvalue()


class Unit2MigrationTests(unittest.TestCase):
    def test_lesson_inventory(self):
        for name, count in EXPECTED.items():
            with self.subTest(lesson=name):
                doc = document(name)
                self.assertEqual(doc['id'], name)
                self.assertEqual(len(editors(name)), count)
                self.assertLessEqual(len(doc['blocks']), 200)
                ids = [b['id'] for b in doc['blocks']]
                self.assertEqual(len(ids), len(set(ids)))
                self.assertTrue(all(re.fullmatch(r'[a-z0-9]+(?:-[a-z0-9]+)*', i) and len(i) <= 80 for i in ids))
                self.assertEqual(sum(b['type'] == 'question' and b['id'].startswith('reflection-') for b in doc['blocks']), 5)
                self.assertNotRegex(json.dumps(doc), r'(?i)\b(jupyter|notebook|kernel)\b')

    def test_all_tables_rectangular(self):
        for name in EXPECTED:
            for b in document(name)['blocks']:
                if b['type'] == 'table':
                    self.assertTrue(all(len(row) == len(b['headers']) for row in b['rows']))

    def test_all_editors_parse_and_run_independently_on_fake_hardware(self):
        for name in EXPECTED:
            for identifier, source in editors(name).items():
                with self.subTest(lesson=name, editor=identifier):
                    ast.parse(source)
                    self.assertLessEqual(len(source.encode()), 65536)
                    sim = Simulation()
                    sim.run(source)
                    self.assertTrue(all(c.closed and not c.moving for c in sim.instances))
                    if name == 'using-your-car':
                        self.assertFalse(any(e[0] in {'forward', 'backward', 'left', 'right'} for e in sim.events))
                    if name == 'navigate-a-track':
                        self.assertEqual(sim.events, [])  # both run flags are false
                    if name == 'driving-and-steering':
                        self.assertEqual(sim.events[-3:], [('stop',), ('center',), ('close',)])

    def test_battery_measurement_survives_close_within_program(self):
        sim = Simulation()
        output = sim.run(editors('using-your-car')['battery-reading'])
        self.assertIn('7.4 V', output)
        self.assertIn('Team battery reading:', output)
        self.assertEqual(sim.events, [('create',), ('battery_voltage',), ('close',)])

    def test_distance_error_closes_car(self):
        sim = Simulation(failure='distance')
        with self.assertRaisesRegex(RuntimeError, 'simulated distance'):
            sim.run(editors('using-your-car')['distance-reading'])
        self.assertEqual(sim.events[-1], ('close',))
        self.assertTrue(sim.instances[0].closed)

    def test_movement_error_attempts_stop_and_close(self):
        sim = Simulation(failure='forward')
        with self.assertRaisesRegex(RuntimeError, 'simulated forward'):
            sim.run(editors('driving-and-steering')['first-movement'])
        self.assertEqual(sim.events[-3:], [('stop',), ('center',), ('close',)])

    def test_stop_failure_still_attempts_close(self):
        sim = Simulation(failure='stop')
        with self.assertRaisesRegex(RuntimeError, 'simulated stop'):
            sim.run(editors('driving-and-steering')['first-movement'])
        self.assertEqual(sim.events[-2:], [('stop',), ('close',)])

    def test_combined_motion_stops_between_stages(self):
        sim = Simulation()
        sim.run(editors('driving-and-steering')['driving-and-steering'])
        self.assertEqual(sim.events, [('create',), ('left', 20), ('forward', 20), ('sleep', 1), ('stop',), ('sleep', 1), ('right', 20), ('forward', 20), ('sleep', 1), ('stop',), ('center',), ('close',)])

    def test_track_helper_rejects_invalid_movement(self):
        sim = Simulation()
        sim.run(editors('navigate-a-track')['curved-path'])
        car = sim.Car()
        for speed, seconds in [(0, 1), (31, 1), (20, 0), (20, 2.1), (float('nan'), 1), (20, float('inf'))]:
            with self.subTest(speed=speed, seconds=seconds), self.assertRaises(ValueError):
                sim.namespace['drive_for'](car, speed, seconds)
        self.assertEqual(sim.events, [('create',)])
        sim.namespace['drive_for'](car, 20, 0.5)
        self.assertEqual(sim.events[-3:], [('forward', 20), ('sleep', 0.5), ('stop',)])
        sim.namespace['finish_driving'](car)
        self.assertTrue(car.closed)


if __name__ == '__main__':
    unittest.main()
