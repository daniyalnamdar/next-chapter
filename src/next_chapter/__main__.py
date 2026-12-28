"""Start Next Chapter: python -m next_chapter."""
import os

import uvicorn

from next_chapter.web.app import create_app


def main():
    app = create_app(os.environ.get('TRACKER_DATABASE'), os.environ.get('TRACKER_CALENDAR'))
    app.state.job_radar.start()
    uvicorn.run(
        app, host='127.0.0.1', port=int(os.environ.get('PORT', '5055')),
        workers=1,  # else WEB_CONCURRENCY can ask for more, and uvicorn then refuses an app object
        # No proxy stands in front, so a forwarded header must not change the scheme that the origin check compares.
        proxy_headers=False,
        http='h11',  # else uvicorn takes another reader when one is installed, and that one does not know the limit below
        # How much of a request head may arrive in pieces before it is complete. The default is 16 KB, and cookies of other apps on localhost count too.
        h11_max_incomplete_event_size=65536)


if __name__ == '__main__':
    main()
