"""Small, evidence-based compatibility fixes for the recovered LAN service."""
import json
from http import HTTPStatus


def install():
    import lan_transfer
    handler = lan_transfer._TransferHandler
    if getattr(handler, '_studio_pair_validation', False):
        return
    original_post = handler.do_POST

    def do_post(self):
        if (self._parsed().path != '/pair'
                or 'application/json' not in self.headers.get('Content-Type', '')):
            return original_post(self)
        if not self._authorize(paired=False):
            return
        try:
            payload = json.loads(self._body().decode('utf-8'))
            if not isinstance(payload, dict) or not isinstance(payload.get('code'), str):
                raise ValueError('配对请求必须是包含文本 code 的 JSON 对象。')
        except (ValueError, UnicodeDecodeError) as exc:
            self._json(HTTPStatus.BAD_REQUEST, {'error': str(exc)})
            return
        paired, message = self.manager._pair(payload['code'])
        self._json(HTTPStatus.OK if paired else HTTPStatus.FORBIDDEN,
                   {'paired': paired, 'message': message})

    handler.do_POST = do_post
    handler._studio_pair_validation = True
