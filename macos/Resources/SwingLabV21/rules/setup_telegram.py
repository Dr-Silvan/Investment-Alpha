"""Interactive local-only pairing; never prints tokens or Telegram responses."""
import getpass
import json
import re
import secrets
import subprocess
import urllib.request
import urllib.error

SERVICE = 'Investing.signal-engine.telegram'


def api(token, method, **payload):
    request = urllib.request.Request(
        'https://api.telegram.org/bot' + token + '/' + method,
        data=json.dumps(payload).encode(),
        headers={'Content-Type': 'application/json'}, method='POST')
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            result = json.load(response)
    except Exception:
        raise RuntimeError('텔레그램 연결 실패. 인터넷 연결과 토큰을 확인해 주세요.') from None
    if not result.get('ok'):
        raise RuntimeError('텔레그램 요청이 거절되었습니다. 토큰과 봇 설정을 확인해 주세요.')
    return result['result']


def find_chat(updates, code):
    chats = set()
    for update in updates:
        message = update.get('message', {})
        chat = message.get('chat', {})
        sender = message.get('from', {})
        if (message.get('text', '').strip() == code
                and chat.get('type') == 'private'
                and not sender.get('is_bot', False)
                and sender.get('id') == chat.get('id')):
            chats.add(chat['id'])
    if len(chats) > 1:
        raise RuntimeError('연결 요청이 여러 계정에서 왔습니다. 다시 실행해 주세요.')
    return next(iter(chats), None)


def save_credentials(token, chat_id):
    # macOS Keychain stores the secret; no token in project files or shell history.
    result = subprocess.run([
        '/usr/bin/security', 'add-generic-password', '-U',
        '-s', SERVICE, '-a', 'personal-bot',
        '-w', json.dumps({'token': token, 'chat_id': chat_id})],
        capture_output=True)
    if result.returncode:
        raise RuntimeError('맥 키체인 저장에 실패했습니다. 자동 알림은 연결되지 않았습니다.')


def main():
    print('주식 알림 — 개인 텔레그램 연결\n토큰은 화면에 표시되거나 프로젝트 파일에 저장되지 않습니다.')
    token = getpass.getpass('BotFather 토큰을 붙여넣고 Enter: ').strip()
    if not re.fullmatch(r'\d+:[A-Za-z0-9_-]{20,}', token):
        raise RuntimeError('토큰 형식을 확인해 주세요. BotFather에서 받은 토큰 전체가 필요합니다.')
    bot = api(token, 'getMe')
    print('확인된 봇: @' + bot['username'])
    if api(token, 'getWebhookInfo').get('url'):
        raise RuntimeError('이 봇은 다른 서비스에 연결되어 있습니다. 새 개인 봇으로 실행해 주세요.')
    code = '연결-' + secrets.token_hex(5)
    print('\n아이폰에서 내 봇 대화창에 다음 문구를 그대로 보내 주세요:\n\n' + code + '\n')
    chat_id = None
    offset = 0
    for _ in range(5):
        input('문구를 보냈으면 Enter (취소: Control+C): ')
        updates = api(token, 'getUpdates', offset=offset, timeout=0,
                      allowed_updates=['message'], limit=100)
        chat_id = find_chat(updates, code)
        if chat_id is not None:
            break
        if updates:
            offset = max(u['update_id'] for u in updates) + 1
        print('연결 문구를 찾지 못했습니다. 위 봇에 정확하게 보냈는지 확인해 주세요.')
    if chat_id is None:
        raise RuntimeError('연결되지 않았습니다. 다시 실행해 주세요.')
    save_credentials(token, chat_id)
    api(token, 'sendMessage', chat_id=chat_id,
        text='🔔 주식 알림 연결 시험\n맥북에서 보낸 시험 메시지입니다.\n실제 종목 신호가 아닙니다. 자동 장 마감 알림은 아직 가동 전입니다.',
        disable_notification=False)
    print('\n시험 메시지 전송 성공. 아이폰 수신을 확인해 주세요.\n자동 장 마감 알림은 아직 가동되지 않았습니다.')


if __name__ == '__main__':
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print('\n연결을 중단했습니다.')
    except RuntimeError as error:
        print('\n' + str(error))
    except Exception:
        print('\n연결 중 오류가 발생했습니다. 토큰 없이 오류 상황만 알려 주세요.')
