import asyncio
import socketio

async def test_connection():
    sio = socketio.AsyncClient()
    try:
        await sio.connect(
            'https://chainworks-api.ngrok.io',
            headers={'Authorization': f''},
            transports=['websocket']
        )
        print('Connected to the server.')
        await sio.disconnect()
    except Exception as e:
        print('Connection failed:', e)

if __name__ == '__main__':
    asyncio.run(test_connection())
