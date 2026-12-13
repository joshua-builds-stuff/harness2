# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Filter OpenCode's output before the standalone runners persist logs and events.

Keep this module independent of config. Importing config would reload the host
.env file into a runner whose environment has already been scrubbed.
"""

from __future__ import annotations

import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager


@contextmanager
def filtered_streams(stdout, stderr, env):
    """Drain both pipes concurrently, preserving partial trajectories on timeout."""
    key = env.get(env.get("HARNESS2_OPENCODE_KEY_ENV", ""))
    if not key:
        yield stdout, stderr
        return

    def drain(reader, target):
        with os.fdopen(reader, encoding="utf-8", errors="replace") as source:
            for line in source:
                target.write(line.replace(key, "[redacted]"))
                target.flush()

    with ThreadPoolExecutor(max_workers=2) as pool:
        out_r, out_w = os.pipe()
        err_r, err_w = os.pipe()
        copies = (pool.submit(drain, out_r, stdout), pool.submit(drain, err_r, stderr))
        with (
            os.fdopen(out_w, "w", encoding="utf-8") as out,
            os.fdopen(err_w, "w", encoding="utf-8") as err,
        ):
            yield out, err
        for copy in copies:
            copy.result()
