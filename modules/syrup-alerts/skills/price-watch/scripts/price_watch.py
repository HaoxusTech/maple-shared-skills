"""Send a typed private price watch request to the installed InkBox service."""

import json
import os
import socket
import struct
import sys


def read_exactly(connection, size):
    output = bytearray()
    while len(output) < size:
        chunk = connection.recv(size-len(output))
        if not chunk:
            raise OSError('Incomplete watch receipt')
        output.extend(chunk)
    return bytes(output)


def exchange(raw):
    if not 0 < len(raw) <= 4096:
        raise ValueError('A bounded price watch request is required')
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as connection:
        connection.settimeout(100)
        connection.connect('/relay/ext.sock')
        peer = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize('3i'))
        if struct.unpack('3i', peer)[1] != int(os.environ['MAPLE_INKBOX_UID']):
            raise ValueError('Unverified price watch service')
        connection.sendall(struct.pack('!I', len(raw)) + raw)
        size = struct.unpack('!I', read_exactly(connection, 4))[0]
        if not 0 < size <= 1024 * 1024:
            raise ValueError('Invalid watch receipt')
        response = json.loads(read_exactly(connection, size))
        if not isinstance(response, dict) or response.get('status') not in (
                'saved', 'listed', 'removed', 'unavailable', 'unconfirmed'):
            raise ValueError('Invalid watch receipt')
        return response


if __name__ == '__main__':
    try:
        result = exchange(sys.stdin.buffer.read(4097))
    except FileNotFoundError:
        result = {'status': 'unavailable', 'reason': 'Price watch setup is unavailable in this conversation.'}
    except (OSError, ValueError, KeyError):
        result = {'status': 'unconfirmed',
                  'reason': 'I could not confirm the price watch. Check your saved watches before trying again.'}
    print(json.dumps(result, ensure_ascii=True))
