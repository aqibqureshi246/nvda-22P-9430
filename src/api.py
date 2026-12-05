import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Response
from prometheus_client import CONTENT_TYPE_LATEST

from src.config import Settings
from src.replay import Agent


@asynccontextmanager
async def lifespan(app):
    agent = Agent(Settings.from_environment())
    app.state.agent = agent
    task = asyncio.create_task(agent.run()) if agent.config.mode == 'replay' else None
    try:
        yield
    finally:
        await agent.stop(task)


app = FastAPI(title='NVDA Market Intelligence', version='1.0', lifespan=lifespan)


@app.get('/health')
def health():
    return {'status': 'ok', 'roll_no': app.state.agent.config.roll_no}


@app.get('/ready')
def ready(response: Response):
    agent = app.state.agent
    ready_state = agent.manifest is not None and agent.state != 'AUTH_ERROR'
    if not ready_state:
        response.status_code = 503
    return {'ready': ready_state, 'model_version': agent.manifest['model_version'] if agent.manifest else None}


@app.get('/prediction/latest')
def prediction():
    prediction = app.state.agent.store.latest_attempt()
    if prediction is None:
        raise HTTPException(404, 'No prediction has been attempted')
    return prediction


@app.get('/metrics')
def metrics():
    return Response(app.state.agent.metrics.render(), headers={'Content-Type': CONTENT_TYPE_LATEST})


@app.get('/agent/status')
def status():
    agent = app.state.agent
    return {'roll_no': agent.config.roll_no, 'last_event_id': agent.last_event, 'state': agent.state,
            'last_action': agent.last_action, 'model_version': agent.manifest['model_version'] if agent.manifest else None,
            'drift_detected': agent.flag, 'last_receipt_id': agent.store.last_receipt()}
