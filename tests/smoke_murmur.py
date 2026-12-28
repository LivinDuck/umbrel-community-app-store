#!/usr/bin/env python3
"""Run the packaged Murmur image against a disposable Hermes protocol fixture."""
import json
import os
from pathlib import Path
import secrets
import subprocess
import tempfile
import time
import urllib.error
import urllib.request

import yaml

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / 'livinduck-murmur-web'

# Test both dashboard token and password sign-in; no agents or model calls.
FIXTURE = r"""
const http = require('node:http');
const token = 'fixture-session-' + require('node:crypto').randomBytes(16).toString('hex');
const { createHash, randomUUID } = require('node:crypto');
const pending = new Map();
const codes = new Map();
const gated = process.env.FIXTURE_AUTH === 'password';
http.createServer(async (req, res) => {
  const path = new URL(req.url, 'http://fixture').pathname;
  if (path === '/') {
    res.setHeader('Content-Type', 'text/html');
    return res.end(gated ? '<script>window.__HERMES_AUTH_REQUIRED__ = true;</script>' : '<script>window.__HERMES_SESSION_TOKEN__ = "' + token + '";</script>');
  }
  res.setHeader('Content-Type', 'application/json');
  if (path === '/api/status') return res.end(JSON.stringify({
    version: '1.0.0', auth_required: gated, install_id: 'murmur-ci-fixture'
  }));
  if (path === '/api/auth/providers') return res.end('{"providers":[{"name":"basic","supports_password":true}]}');
  // Murmur 0.25.1 uses native PKCE for password sign-in. Older upgrade
  // sources still need the dashboard's cookie response below.
  if (gated && path === '/auth/native/authorize') {
    const challenge = new URL(req.url, 'http://fixture').searchParams.get('code_challenge');
    if (!challenge) { res.statusCode = 400; return res.end('{}'); }
    const id = randomUUID();
    pending.set(id, challenge);
    res.writeHead(302, {'Location': '/login', 'Set-Cookie': 'hermes_session_pkce=' + id + '; Path=/; HttpOnly'});
    return res.end();
  }
  if (gated && path === '/auth/native/token') {
    let raw = ''; for await (const chunk of req) raw += chunk;
    const { code, code_verifier } = JSON.parse(raw);
    const challenge = codes.get(code);
    codes.delete(code);
    if (!challenge || !code_verifier || createHash('sha256').update(code_verifier).digest('base64url') !== challenge) {
      res.statusCode = 400; return res.end('{}');
    }
    return res.end(JSON.stringify({access_token: token, expires_at: Date.now() / 1000 + 900}));
  }
  if (path === '/auth/password-login') {
    let raw = ''; for await (const chunk of req) raw += chunk;
    const body = JSON.parse(raw);
    if (body.username !== 'fixture-user' || body.password !== 'fixture-password') {
      res.statusCode = 401; return res.end('{}');
    }
    const id = req.headers.cookie?.match(/^hermes_session_pkce=([^;]+)$/)?.[1];
    if (id) {
      if (!pending.has(id)) { res.statusCode = 400; return res.end('{}'); }
      const code = randomUUID();
      codes.set(code, pending.get(id));
      pending.delete(id);
      return res.end(JSON.stringify({ok: true, next: 'http://127.0.0.1/?code=' + code}));
    }
    res.setHeader('Set-Cookie', 'hermes_session_at=' + token + '; Path=/; Max-Age=900; HttpOnly');
    return res.end('{}');
  }
  if (gated ? req.headers.authorization !== 'Bearer ' + token : req.headers['x-hermes-session-token'] !== token) {
    res.statusCode = 401;
    return res.end('{"error":"unauthorized"}');
  }
  if (path === '/api/sessions') return res.end('{"sessions":[{"id":"existing-chat","title":"Existing Hermes conversation"}]}');
  res.end('{}');
}).listen(18789, '0.0.0.0');
"""


def main(auth, upgrade=False):
    package = yaml.safe_load((APP / 'docker-compose.yml').read_text())
    manifest = yaml.safe_load((APP / 'umbrel-app.yml').read_text())
    assert set(package['services']) == {'app_proxy', 'web'}
    assert manifest['dependencies'] == ['hermes-agent']
    proxy = package['services'].pop('app_proxy')['environment']
    assert proxy['APP_HOST'] == manifest['id'] + '_web_1'
    assert proxy.get('PROXY_AUTH_ADD') != 'false'
    assert all(path.endswith(('.png', '.svg', '.webmanifest'))
               for path in proxy['PROXY_AUTH_WHITELIST'].split(','))
    web = package['services']['web']
    assert 'ports' not in web and 'network_mode' not in web
    assert not any(key.startswith('MURMUR_BUILTIN_HERMES_') for key in web['environment'])
    assert 'HERMES_URL' not in web['environment']
    assert not {'MURMUR_HERMES_KEY', 'MURMUR_HERMES_KEY_URL'} & web['environment'].keys()
    # Suppress polling in the 0.20 upgrade fixture; 0.21 ignores this retired setting.
    web['environment']['MURMUR_APP_STORES'] = 'none'
    target_image = web['image']
    if upgrade:
        # Test an upgrade from a previously shipped image.
        web['image'] = upgrade
    hermes_url = 'http://hermes-agent_web_1:18789'
    package.pop('version', None)

    with tempfile.TemporaryDirectory(prefix='murmur-smoke-') as tmp:
        work = Path(tmp)
        data = work / 'data/murmur'
        data.mkdir(parents=True)
        # Emulate Umbrel's uid 1000 app data ownership, not world-writable state.
        subprocess.run(['sudo', 'chown', '-R', '1000:1000', str(data)], check=True)
        fixture = work / 'fixture.cjs'
        fixture.write_text(FIXTURE)
        web['ports'] = ['127.0.0.1::3000']
        package['services']['hermes-fixture'] = {
            'image': web['image'],
            'init': True,
            'command': ['node', '/fixture.cjs'],
            'environment': {'FIXTURE_AUTH': auth},
            'volumes': [str(fixture) + ':/fixture.cjs:ro'],
            'networks': {'default': {'aliases': ['hermes-agent_web_1']}},
            'healthcheck': {
                'test': ['CMD', 'wget', '-qO-', 'http://127.0.0.1:18789/api/status'],
                'interval': '2s', 'timeout': '2s', 'retries': 10,
            },
        }
        file = work / 'compose.yml'
        file.write_text(yaml.safe_dump(package, sort_keys=False))
        env = dict(os.environ, APP_DATA_DIR=tmp)
        project = 'murmur-smoke-' + secrets.token_hex(4)

        def compose(*args, capture=False):
            return subprocess.run(
                ['docker', 'compose', '-p', project, '-f', str(file), *args],
                env=env, check=True, text=True, capture_output=capture)

        base = ''

        def request(path, body=None, method=None, origin=None):
            headers = {'Content-Type': 'application/json', 'Origin': origin or base}
            req = urllib.request.Request(
                base + path, headers=headers, method=method,
                data=json.dumps(body).encode() if body is not None else None)
            try:
                with urllib.request.urlopen(req, timeout=20) as response:
                    return response.status, response.read().decode()
            except urllib.error.HTTPError as error:
                return error.code, error.read().decode()

        def ready():
            nonlocal base
            port = compose('port', 'web', '3000', capture=True).stdout.strip().rsplit(':', 1)[1]
            base = 'http://127.0.0.1:' + port
            for attempt in range(30):
                try:
                    code, body = request('/murmur/connection')
                    if code == 200 and json.loads(body)['status'] == 'connected':
                        return json.loads(body)
                except (OSError, ValueError):
                    pass
                time.sleep(2)
            raise AssertionError('Murmur could not connect to the external Hermes fixture')

        def saved_settings():
            return json.loads(compose('exec', '-T', 'web', 'node', '-e',
                "process.stdout.write(require('node:fs').readFileSync('/data/murmur.json'))",
                capture=True).stdout)

        try:
            # Password case also exercises an update from the original fixed URL.
            if auth == 'password':
                web['environment']['HERMES_URL'] = hermes_url
                file.write_text(yaml.safe_dump(package, sort_keys=False))
                compose('up', '-d', '--wait', '--wait-timeout', '120')
                assert saved_settings()['setupSeen']
                del web['environment']['HERMES_URL']
                file.write_text(yaml.safe_dump(package, sort_keys=False))
            compose('up', '-d', '--wait', '--wait-timeout', '120')
            port = compose('port', 'web', '3000', capture=True).stdout.strip().rsplit(':', 1)[1]
            base = 'http://127.0.0.1:' + port
            code, body = request('/murmur/setup')
            setup = json.loads(body)
            assert code == 200 and not setup['decided'] and setup['builtin'] is None, setup
            found = next(item for item in setup['found'] if item['url'] == hermes_url)
            credentials = {'username': 'fixture-user', 'password': 'fixture-password'} if auth == 'password' else {}
            if auth == 'password':
                assert found['needsSignIn']
                assert request('/murmur/setup', {'use': 'found', 'id': found['id']})[0] == 422
                assert request('/murmur/setup', {'use': 'found', 'id': found['id'], 'username': 'fixture-user', 'password': 'wrong'})[0] == 422
                assert not json.loads(request('/murmur/setup')[1])['decided']
            code, body = request('/murmur/setup', {'use': 'found', 'id': found['id'], **credentials})
            assert code == 200, body
            connected = ready()
            assert connected['source'] == 'saved' and not connected['managed']
            connection_path = '/murmur/connections/' + connected['id']
            assert connected['url'] == hermes_url
            assert 'fixture-session-' not in json.dumps(connected)
            code, html = request('/')
            assert code == 200 and '<html' in html and '/assets/' in html
            code, body = request('/murmur/setup')
            setup = json.loads(body)
            assert code == 200 and setup['decided'] and setup['builtin'] is None
            code, body = request('/hermes/api/sessions')
            assert code == 200 and 'existing-chat' in body
            assert 'fixture-session-' not in body
            assert request('/hermes/api/sessions', origin='https://untrusted.example')[0] == 403
            assert request(connection_path, {'name': 'Untrusted'}, 'PATCH',
                           origin='https://untrusted.example')[0] == 403
            assert request(connection_path, {'url': hermes_url, **credentials}, 'PATCH')[0] == 200
            assert request(connection_path, {'name': 'My existing Hermes'}, 'PATCH')[0] == 200
            settings = saved_settings()
            assert settings['connections'][0]['name'] == 'My existing Hermes'
            mode = compose('exec', '-T', 'web', 'node', '-e',
                "console.log(require('node:fs').statSync('/data/murmur.json').mode & 0o777)",
                capture=True).stdout.strip()
            assert int(mode) == 0o600

            previous_push_key = None
            if upgrade and any(version in upgrade for version in (':v0.8.0@', ':v0.9.0@', ':v0.11.0@', ':v0.11.1@', ':0.11.1-patch.1-', ':0.13.0-patch.1-', ':0.15.0-patch.1-', ':0.15.2-patch.1-', ':0.15.3-patch.1-', ':0.15.4-patch.1-', ':0.16.1-patch.1-', ':0.17.0-patch.1-', ':0.20.0-patch.1-', ':0.21.0-patch.1-', ':v0.22.', ':v0.23.0@', ':v0.24.0@', ':v0.25.1@')):
                previous_push_key = json.loads(request('/murmur/notifications')[1])['key']

            if upgrade:
                web['image'] = target_image
                file.write_text(yaml.safe_dump(package, sort_keys=False))
                compose('up', '-d', '--wait', '--wait-timeout', '120', 'web')
                upgraded = ready()
                assert upgraded['id'] == connected['id']
                assert upgraded['name'] == 'My existing Hermes'
                assert upgraded['source'] == 'saved' and not upgraded['managed']
                assert saved_settings() == settings
                setup = json.loads(request('/murmur/setup')[1])
                assert setup['decided'] and setup['builtin'] is None
                assert request('/hermes/api/sessions')[0] == 200

            assert ready()['hermesVersion'] == '1.0.0'

            # Load the platform-specific native library without enabling a relay
            # or pairing devices. Cross-origin requests cannot turn it on.
            code, body = request('/murmur/anywhere')
            anywhere = json.loads(body)
            assert code == 200 and anywhere['available'] and not anywhere['on']
            assert anywhere['phones'] == []
            assert request('/murmur/anywhere', {'on': True}, method='PUT',
                           origin='https://untrusted.example')[0] == 403
            assert request('/murmur/anywhere/code', {},
                           origin='https://untrusted.example')[0] == 403
            assert not json.loads(request('/murmur/anywhere')[1])['on']

            # Provider credentials must not be revealed through the authenticated proxy.
            assert request('/hermes/api/env/reveal', {'key': 'OPENAI_API_KEY'})[0] == 403
            assert request('/hermes/api/env/reveal', {})[0] == 403

            # 0.8.0 stores push keys in the existing /data mount, without a subscription
            # or external push request. Registration must still reject cross-origin writes.
            code, body = request('/murmur/notifications')
            notifications = json.loads(body)
            assert code == 200 and notifications['key'] and not notifications['known']
            if previous_push_key:
                assert notifications['key'] == previous_push_key
            assert request('/murmur/notifications/devices', {},
                           origin='https://untrusted.example')[0] == 403
            assert request('/murmur/notifications/devices', {})[0] == 422
            notification_mode = compose('exec', '-T', 'web', 'node', '-e',
                "console.log(require('node:fs').statSync('/data/notifications.json').mode & 0o777)",
                capture=True).stdout.strip()
            assert int(notification_mode) == 0o600

            # New 0.16 APIs retain origin protection and validate agent identifiers.
            for endpoint in ('/murmur/services/share', '/murmur/matrix/sign-in',
                             '/murmur/matrix/connect', '/murmur/matrix/disconnect'):
                assert request(endpoint, {}, origin='https://untrusted.example')[0] == 403
            assert request('/murmur/made?agent=../outside')[0] == 400
            # Album covers must reject malformed identifiers before contacting an Umbrel.
            assert request('/murmur/umbrel/photo?agent=default&server=umbrel&album=../outside')[0] == 400

            # New persisted browser previews stay private and survive recreation.
            frame_path = '/murmur/browser-frames/existing-chat/fixture-step'
            picture = bytes([255, 216, 255, 224]) + bytes(58) + bytes([255, 217])
            def frame_request(method='GET', origin=None):
                req = urllib.request.Request(base + frame_path, method=method,
                    headers={'Origin': origin or base, 'Content-Type': 'image/jpeg'},
                    data=picture if method == 'PUT' else None)
                try:
                    with urllib.request.urlopen(req, timeout=20) as response:
                        return response.status, response.read()
                except urllib.error.HTTPError as error:
                    return error.code, error.read()
            assert frame_request('PUT', 'https://untrusted.example')[0] == 403
            assert frame_request('PUT')[0] == 200
            assert frame_request() == (200, picture)
            assert request('/murmur/ask-again', {}, origin='https://untrusted.example')[0] == 403
            assert json.loads(request('/murmur/ask-again')[1]) == {'held': []}

            compose('restart', 'web')
            assert ready()['name'] == 'My existing Hermes'
            compose('up', '-d', '--force-recreate', '--wait', '--wait-timeout', '120', 'web')
            assert ready()['name'] == 'My existing Hermes'
            assert saved_settings() == settings
            assert json.loads(request('/murmur/notifications')[1])['key'] == notifications['key']

            assert frame_request() == (200, picture)

            # Hermes restarts rotate its token. Murmur must recover without storing it.
            compose('restart', 'hermes-fixture')
            for attempt in range(30):
                code, body = request('/hermes/api/sessions')
                if code == 200 and 'existing-chat' in body:
                    break
                time.sleep(2)
            else:
                raise AssertionError('Hermes token refresh failed after restart')
            assert request(connection_path, method='DELETE')[0] == 200
            assert not json.loads(request('/murmur/setup')[1])['decided']
            print(f'PASS ({auth}, upgrade={upgrade}): server choice, sign-in, editable connection, persistence and reconnect')
        except Exception:
            compose('logs', '--tail', '80')
            raise
        finally:
            compose('down', '--volumes', '--remove-orphans')
            subprocess.run(['sudo', 'rm', '-rf', str(work / 'data')], check=True)


if __name__ == '__main__':
    upgrades = (
        False,
        'ghcr.io/getumbrel/murmur:v0.5.1@sha256:7a2cea6e1dc0f5a37127f367a9c278586cb1b047557a258e4082a3d78fc3b732',
        'ghcr.io/getumbrel/murmur:v0.7.0@sha256:803766f5ed8514c7d13d3c5a714d2ab7ac6a9c52d4d986ea53bf802ef458ce4d',
        'ghcr.io/getumbrel/murmur:v0.7.1@sha256:9f108714aa42d8880ff6b1eabd5ed7359d67fab37577d251b07f6f4cca084406',
        'ghcr.io/getumbrel/murmur:v0.8.0@sha256:9c35e0fd6da1b979038e9a4684047bea9a9599af2c13e9696c92143447898475',
        'ghcr.io/getumbrel/murmur:v0.9.0@sha256:4137c76a7636c3bd7fd963bf8a98d5a302fba728e0fac0de14681124f6a875a4',
        'ghcr.io/getumbrel/murmur:v0.11.0@sha256:9997c671052d5679ea1ede56645e3574e926b5761b1ae3cf94380b96b20fac14',
        'ghcr.io/getumbrel/murmur:v0.11.1@sha256:0bbf9af2016f8e57856e6ebf729b6a0c8fb864bb5513dd555167f61edf5bd289',
        'ghcr.io/livinduck/murmur-web:0.11.1-patch.1-e2730f581ab3875c6fe99b38c6de47c2c3793fa4@sha256:f058bb25bb06cfe64b23069b0ada04de2f079c591a6fdd35cdcf1e2248afbff5',
        'ghcr.io/livinduck/murmur-web:0.13.0-patch.1-83ed9a8f71c47a14bd24285287a29fd6fed91370@sha256:6a5f3a7933e7a9cf45683462381bd35ef289e878f7b60eb0cd5a7d699c51ec82',
        'ghcr.io/livinduck/murmur-web:0.15.0-patch.1-d71341701e5cdfefc825fb0cda66cc5d1c08d1c9@sha256:f2477cba4a4c9028947a94266249c8754698474db7aac14f40eebf10a8ca3b22',
        'ghcr.io/livinduck/murmur-web:0.15.2-patch.1-b75060ba8edab67796afddbbc40b0c33302b9d93@sha256:ca8e76809331b483d35c1a624db8b740653f2aa58642f553cea0d44db536acf5',
        'ghcr.io/livinduck/murmur-web:0.15.3-patch.1-9e1b7b1cb899c5825430506112a1cdb59caaa073@sha256:bf2d9c14f76d93856757192a9c3ef33afdb185a3da6f345099d50a3fafef80fe',
        'ghcr.io/livinduck/murmur-web:0.15.4-patch.1-b1c2a267a4324798bfa55b41eb298fdfc59b4264@sha256:9211d5d843941c33d5e52d8da6c68cb408cab6ff1bb76487089087f73be8f1b9',
        'ghcr.io/livinduck/murmur-web:0.16.1-patch.1-6f77d1dacbc167c5920a7b2a2867d8c7b2a1a8d4@sha256:bf3a18fe5b4840917ac1836312e95883595ed3ba350316f50ef8ce06d7269226',
        'ghcr.io/livinduck/murmur-web:0.17.0-patch.1-6e96d2d9c89e7cd332aafa981a4a06be5e51a0a6@sha256:383882d552881c5d8b34229640c6e282069b570512cde1dae32c3ff71797d9c4',
        'ghcr.io/livinduck/murmur-web:0.20.0-patch.1-6f18eab4022c3724a10e3f8989286e60397c7820@sha256:7a9c18b5bf13c40edf675878d0ef046a01d77b26c63d44ff22f69e7dc9ea722a',
        'ghcr.io/livinduck/murmur-web:0.21.0-patch.1-9263cbf39a2fe8d6aa28fd7265adb40e57d30ea3@sha256:df8d51fa8ec873468b7ad53ca4f6af041153be8580dcdbcc27e473e4b6dd4db9',
        'ghcr.io/getumbrel/murmur:v0.22.0@sha256:cc7e2000fddaf0b69d9fb5420cecbb76019d9923d348c9ac43ff74059ff97388',
        'ghcr.io/getumbrel/murmur:v0.22.1@sha256:07b94a2f013332f6f0f7bee95430ce5f693e0ca194fdb941fd880bf5521a66a4',
        'ghcr.io/getumbrel/murmur:v0.23.0@sha256:aa70ef7caa2df569b9c73d71ef4dbf05b53884aab506078f16532551e46e8db1',
        'ghcr.io/getumbrel/murmur:v0.24.0@sha256:b2428fc100f5c7b6bb7eca94b0deb48aede9dfb37da1e833a8ebbbb5e25c9659',
        'ghcr.io/getumbrel/murmur:v0.25.1@sha256:46a680fbcb8d638df229466d8f9ae06a274c7d19d91e9323351881a572e040b9',
    )
    # Each case has an isolated Compose project, data directory and random port.
    # Run small batches so growing upgrade coverage fits the CI time limit.
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=4) as pool:
        cases = [pool.submit(main, auth, upgrade) for upgrade in upgrades
                 for auth in ('token', 'password')]
        for case in cases:
            case.result()
