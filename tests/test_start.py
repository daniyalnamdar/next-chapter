import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI

from next_chapter.__main__ import main


class StartTests(unittest.TestCase):
    def test_main_listens_on_this_computer_only_with_the_port_from_the_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            files = {'TRACKER_DATABASE': str(Path(directory) / 'tracker.sqlite3'), 'TRACKER_CALENDAR': str(Path(directory) / 'calendar.json')}
            for environment, port in ((files | {'PORT': '5057'}, 5057), (files, 5055)):
                with self.subTest(port=port), patch.dict(os.environ, environment), patch('uvicorn.run') as run, \
                        patch('next_chapter.jobs.job_search.JobRadar.start', autospec=True) as radar:
                    if 'PORT' not in environment:
                        os.environ.pop('PORT', None)
                    main()
                    app = run.call_args.args[0]
                    self.assertIsInstance(app, FastAPI)
                    run.assert_called_once_with(app, host='127.0.0.1', port=port, workers=1, proxy_headers=False, http='h11',
                                                h11_max_incomplete_event_size=65536)
                    radar.assert_called_once_with(app.state.job_radar)


if __name__ == '__main__':
    unittest.main()
