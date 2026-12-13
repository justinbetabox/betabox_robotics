"""Production model and HTTP integration tests without privileged writes."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from betabox_robotics.launchpad.curriculum.installed import InstalledCurriculum
from betabox_robotics.launchpad.routes import installed_curriculum as routes
from betabox_robotics.launchpad.routes import learn
from betabox_robotics.curriculum_format.registry import DiscoveryResult, DiscoveryIssue
from betabox_robotics.curriculum_format.archive import PackageError

ID = 'route-test'
VERSION = '1.0.0'
BASE = f'/learn/curricula/{ID}/{VERSION}'
ASSET = f'/api/learn/curricula/{ID}/{VERSION}/assets'
LESSON = 'courses/course/units/unit/lessons/lesson.json'
DOWNLOAD = 'assets/downloads/example.txt'
PAYLOAD = b'0123456789'


def make_release(root):
    def item(identifier, **extra):
        return dict(id=identifier, slug=identifier, title=identifier.title(),
                    description='Description', **extra)
    document = {'id': 'lesson', 'blocks': [{'id': 'text', 'type': 'text', 'content': 'Example'}]}
    files = {LESSON: json.dumps(document).encode(), DOWNLOAD: PAYLOAD}
    records = []
    for relative, data in files.items():
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        records.append(dict(path=relative, size_bytes=len(data), sha256=hashlib.sha256(data).hexdigest()))
    manifest = {
        'curriculum': {'id': ID, 'title': 'Route Test', 'description': 'Test curriculum',
                       'courses': [item('course', units=[item('unit', lessons=[item('lesson')])])]},
        'curriculum_version': VERSION,
        'assets': [{'id': 'example', 'path': DOWNLOAD, 'media_type': 'text/plain'}],
        'files': records,
    }
    # Isolate the already-tested registry permission boundary. All payload
    # reads, hashes, lesson validation and HTTP streaming below are real.
    return SimpleNamespace(manifest=manifest, payload_path=lambda path: root / path,
                           title='Route Test', curriculum_id=ID, version=VERSION)


class InstalledModelTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.model = InstalledCurriculum(make_release(self.root))

    def test_navigation_does_not_read_payload(self):
        with patch.object(self.model.release, 'payload_path', side_effect=AssertionError('payload read')):
            self.assertEqual(self.model.lesson_count, 1)
            self.assertEqual(self.model.get_course('course')['id'], 'course')

    def test_lesson_reads_and_validates(self):
        selection = self.model.get_lesson('course', 'unit', 'lesson')
        self.assertEqual(selection.document['blocks'][0]['content'], 'Example')
        self.assertIsNone(selection.previous_lesson)
        self.assertIsNone(selection.next_lesson)

    def test_corrupt_lesson_is_rejected(self):
        path = self.root / LESSON
        data = path.read_bytes()
        path.write_bytes(data.replace(b'Example', b'Corrupt'))
        with self.assertRaisesRegex(PackageError, 'checksum'):
            self.model.get_lesson('course', 'unit', 'lesson')

    def test_asset_path_does_not_read_file(self):
        with patch.object(Path, 'open', side_effect=AssertionError('asset read')):
            asset, path = self.model.get_asset_file('example')
            self.assertEqual(path, self.root / DOWNLOAD)
            self.assertEqual(asset['media_type'], 'text/plain')
            self.assertIsNone(self.model.get_asset_file('missing'))

    def test_asset_size_mismatch(self):
        (self.root / DOWNLOAD).write_bytes(b'short')
        with self.assertRaisesRegex(PackageError, 'size mismatch'):
            self.model.get_asset_file('example')


class InstalledHTTPTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.release = make_release(Path(temporary.name))
        self.model = InstalledCurriculum(self.release)
        self.allowed = True

        @web.middleware
        async def context(request, handler):
            request[routes.LAUNCHPAD_CONTEXT_KEY] = SimpleNamespace(can=lambda p: self.allowed)
            return await handler(request)

        app = web.Application(middlewares=[context])
        app.router.add_get('/learn', learn.learn_page, name='learn-page')
        routes.setup_installed_curriculum_routes(app)
        p = patch.object(routes, 'load_installed', return_value=self.model)
        self.loader = p.start()
        self.addCleanup(p.stop)
        p = patch.object(routes, 'installed_catalog', return_value=DiscoveryResult((self.release,), ()))
        self.catalog = p.start()
        self.addCleanup(p.stop)
        p = patch.object(routes.aiohttp_jinja2, 'render_template', side_effect=lambda t, r, c: web.Response(text=t))
        self.renderer = p.start()
        self.addCleanup(p.stop)
        self.client = TestClient(TestServer(app))
        await self.client.start_server()
        self.addAsyncCleanup(self.client.close)

    async def page(self, path):
        async with self.client.get(path) as response:
            self.assertEqual(response.status, 200)
            await response.read()
        return self.renderer.call_args.args[2]

    async def test_catalog_links_active_release(self):
        context = await self.page('/learn')
        self.assertEqual(context['installed_curricula'][0]['href'], BASE)
        self.assertFalse(context['catalog_error'])

    async def test_catalog_empty(self):
        self.catalog.return_value = DiscoveryResult((), ())
        context = await self.page('/learn')
        self.assertEqual(context['installed_curricula'], [])
        self.assertFalse(context['catalog_error'])

    async def test_catalog_error(self):
        self.catalog.return_value = DiscoveryResult((), (DiscoveryIssue(ID, 'invalid pointer'),))
        with self.assertLogs(routes.logger.name, level='WARNING'):
            context = await self.page('/learn')
        self.assertTrue(context['catalog_error'])

    async def test_navigation_is_version_pinned(self):
        for path, suffix in ((BASE, '/course'), (BASE+'/course', '/course/unit'),
                             (BASE+'/course/unit', '/course/unit/lesson')):
            context = await self.page(path)
            self.assertEqual(context['cards'][0]['href'], BASE+suffix)
            self.assertEqual(context['page']['eyebrow'], 'Betabox Curriculum')
        context = await self.page(BASE+'/course/unit/lesson')
        self.assertEqual(context['lesson_url']({'slug': 'lesson'}), BASE+'/course/unit/lesson')
        self.assertEqual(context['asset_url']('example'), ASSET+'/example')
        self.assertEqual(context['unit_url'], BASE+'/course/unit')

    async def test_asset_range_and_headers(self):
        async with self.client.get(ASSET+'/example', headers={'Range': 'bytes=2-4'}) as response:
            self.assertEqual(response.status, 206)
            self.assertEqual(await response.read(), b'234')
            self.assertEqual(response.headers['Content-Range'], 'bytes 2-4/10')
            self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')
            self.assertEqual(response.headers['Content-Disposition'], 'attachment; filename="example.txt"')
            self.assertEqual(response.content_type, 'text/plain')
        async with self.client.head(ASSET+'/example') as response:
            self.assertEqual(response.status, 200)
            self.assertEqual(response.headers['Content-Length'], '10')
            self.assertEqual(await response.read(), b'')
        async with self.client.get(ASSET+'/example', headers={'Range': 'bytes=99-100'}) as response:
            self.assertEqual(response.status, 416)

    async def test_permission_denied_before_loading(self):
        self.allowed = False
        for path in (BASE, BASE+'/course', BASE+'/course/unit', BASE+'/course/unit/lesson', ASSET+'/example'):
            async with self.client.get(path) as response:
                self.assertEqual(response.status, 403)
        self.loader.assert_not_called()
        context = await self.page('/learn')
        self.catalog.assert_not_called()
        self.assertFalse(context['can_use_curriculum'])

    async def test_missing_paths(self):
        for path in (BASE+'/missing', BASE+'/course/missing', BASE+'/course/unit/missing', ASSET+'/missing', '/learn/curricula/Bad/1.0.0'):
            async with self.client.get(path) as response:
                self.assertEqual(response.status, 404)

    async def test_missing_release(self):
        self.loader.side_effect = FileNotFoundError()
        async with self.client.get(BASE) as response:
            self.assertEqual(response.status, 404)

    async def test_invalid_release(self):
        self.loader.side_effect = PackageError('invalid manifest')
        with self.assertLogs(routes.logger.name, level='ERROR'):
            async with self.client.get(BASE) as response:
                self.assertEqual(response.status, 503)


if __name__ == '__main__':
    unittest.main()
