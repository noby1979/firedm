"""
    FireDM

    multi-connections internet download manager, based on "LibCurl", and "youtube_dl".

    :copyright: (c) 2019-2021 by Mahmoud Elshahat.
    :license: GNU LGPLv3, see LICENSE for more details.
"""

# worker class

# todo: change docstring to google format and clean unused code

import os
import time
import pycurl

from .config import Status, error_q, jobs_q, max_seg_retries
from .utils import log, set_curl_options, format_bytes, translate_server_code


class Worker:
    def __init__(self, tag=0, d=None):
        self.tag = tag
        self.d = d
        self.seg = None
        self.resume_range = None

        # writing data parameters
        self.file = None
        self.mode = 'wb'  # file opening mode default to new write binary

        self.buffer = 0
        self.timer1 = 0

        # connection parameters
        self.c = pycurl.Curl()
        self.speed_limit = 0
        self.headers = {}

        # minimum speed and timeout, abort if download speed slower than n byte/sec during n seconds
        self.minimum_speed = None
        self.timeout = None

        self.print_headers = True

        # current transfer status (reset for every reuse)
        self.transfer_ok = False
        self.stop_at_size = False
        self.status_code = 0
        self.http_error = False
        self.requested_range = None
        self.server_range_start = None

    def __repr__(self):
        return f"worker_{self.tag}"

    def reuse(self, seg=None, speed_limit=0, minimum_speed=None, timeout=None):
        """Recycle same object again, better for performance as recommended by curl docs"""
        if seg.locked:
            log('Seg', self.seg.basename, 'segment in use by another worker', '- worker', {self.tag}, log_level=2)
            return False

        self.reset()

        self.seg = seg

        # set lock
        self.seg.locked = True

        self.speed_limit = speed_limit

        # minimum speed and timeout, abort if download speed slower than n byte/sec during n seconds
        self.minimum_speed = minimum_speed
        self.timeout = timeout

        msg = f'Seg {self.seg.basename} start, size: {format_bytes(self.seg.size)} - range: {self.seg.range}'
        if self.speed_limit:
            msg += f'- SL= {self.speed_limit}'
        if self.minimum_speed:
            msg += f'- minimum speed= {self.minimum_speed}, timeout={self.timeout}'

        log(msg, ' - worker', self.tag, log_level=2)

        self.check_previous_download()

        return True

    def reset(self):
        # reset curl options "only", other info cache stay intact, https://curl.haxx.se/libcurl/c/curl_easy_reset.html
        self.c.reset()

        # reset variables
        self.file = None
        self.mode = 'wb'  # file opening mode default to new write binary
        self.buffer = 0
        self.resume_range = None
        self.headers = {}

        self.print_headers = True
        self.transfer_ok = False
        self.stop_at_size = False
        self.status_code = 0
        self.http_error = False
        self.requested_range = None
        self.server_range_start = None

    def check_previous_download(self):
        def overwrite():
            # reset start size and remove value from d.downloaded
            self.report_download(-self.seg.current_size)
            self.mode = 'wb'
            log('Seg', self.seg.basename, 'overwrite the previous part-downloaded segment', ' - worker', self.tag,
                log_level=3)

        # if file doesn't exist will start fresh
        if not os.path.exists(self.seg.name):
            self.mode = 'wb'
            return

        if self.seg.current_size == 0:
            self.mode = 'wb'
            return

        # if no seg.size, we will overwrite current file because resume is not possible
        if not self.seg.size:
            overwrite()
            return

        # at this point file exists and resume is possible
        # case-1: segment is completed before
        if self.seg.current_size == self.seg.size:
            log('Seg', self.seg.basename, 'already completed before', ' - worker', self.tag, log_level=3)
            self.seg.downloaded = True

        # Case-2: over-sized, in case the server sent extra bytes from last session by mistake, truncate file
        elif self.seg.current_size > self.seg.size:
            log('Seg', self.seg.basename, 'over-sized', self.seg.current_size, 'will be truncated to:',
                format_bytes(self.seg.size), ' - worker', self.tag, log_level=3)

            self.seg.downloaded = True
            self.report_download(- (self.seg.current_size - self.seg.size))

            # truncate file
            with open(self.seg.name, 'rb+') as f:
                f.truncate(self.seg.size)

        # Case-3: Resume, with new range
        elif self.seg.range and self.seg.current_size < self.seg.size:
            # set new range and file open mode
            a, b = self.seg.range
            self.resume_range = [a + self.seg.current_size, b]
            self.mode = 'ab'  # open file for append

            # report
            log('Seg', self.seg.basename, 'resuming, new range:', self.resume_range,
                'current segment size:', format_bytes(self.seg.current_size), ' - worker', self.tag, log_level=3)

        # case-x: overwrite
        else:
            overwrite()

    def verify(self):
        """check if segment completed"""
        # a segment that received no data at all is never complete; with an
        # unknown size (0) the "current >= size" test below would wrongly
        # report success for a failed transfer (invalid/expired url,
        # connection refused before any byte), letting the file manager try
        # to merge a segment file that was never created.
        if self.seg.current_size <= 0:
            return False

        # unknown segment size: only a transfer that finished normally can be
        # considered complete. A timeout/cancel/HTTP error may leave a partial
        # file with > 0 bytes that must be retried instead of merged.
        if self.seg.size == 0:
            if not self.transfer_ok:
                return False
            return self._validate_unknown_size_segment()

        # segment has a known size
        if self.seg.current_size >= self.seg.size:
            # already-complete files restored from progress info are valid;
            # stop_at_size means a worker was deliberately cut down to the
            # new size of a dynamically split segment and the received bytes
            # match the requested range start.
            return bool(self.transfer_ok or self.seg.downloaded or self.stop_at_size)

        return False

    def _validate_unknown_size_segment(self):
        """Reject obviously truncated HLS media segments.

        When a server sends a segment without Content-Length and closes the
        connection early, libcurl may treat the short body as a complete
        transfer. Validate the container structure of MPEG-TS and fragmented
        MP4 segments so a truncated segment is retried instead of silently
        producing a shorter video after FFmpeg conversion. Unknown or plain
        payloads are accepted unchanged.
        """
        try:
            name = str(getattr(self.seg, 'name', '') or '')
            if not name or name.endswith('.key'):
                return True
            filesize = os.path.getsize(name)
            if filesize <= 0:
                return False
            with open(name, 'rb') as f:
                head = f.read(16)
            if not head:
                return False

            # MPEG-TS: packets are 188 bytes and start with sync byte 0x47.
            if head[0] == 0x47:
                return filesize % 188 == 0

            # Fragmented MP4: top-level boxes must be complete and the segment
            # must actually contain media data.
            box_types = (b'ftyp', b'styp', b'sidx', b'moof', b'moov', b'mdat',
                         b'free', b'skip', b'emsg', b'prft', b'mfra', b'pdin')
            if len(head) >= 8 and head[4:8] in box_types:
                pos = 0
                saw_mdat = False
                with open(name, 'rb') as f:
                    while pos < filesize:
                        f.seek(pos)
                        hdr = f.read(8)
                        if len(hdr) < 8:
                            return False
                        size = int.from_bytes(hdr[:4], 'big')
                        typ = hdr[4:8]
                        if size == 0:
                            # box extends to end of file
                            if typ == b'mdat':
                                saw_mdat = True
                            pos = filesize
                            break
                        if size == 1:
                            ext = f.read(8)
                            if len(ext) < 8:
                                return False
                            size = int.from_bytes(ext, 'big')
                        if size < 8 or pos + size > filesize:
                            return False
                        if typ == b'mdat':
                            saw_mdat = True
                        pos += size
                return saw_mdat and pos == filesize

            return True
        except Exception:
            return False

    def report_not_completed(self):
        log('Seg', self.seg.basename, 'did not complete', '- done', format_bytes(self.seg.current_size), '- target size:',
            format_bytes(self.seg.size), '- left:', format_bytes(self.seg.size - self.seg.current_size), '- worker', self.tag, log_level=3)

    def report_completed(self):
        # self.debug('worker', self.tag, 'completed', self.seg.name)
        self.seg.downloaded = True

        # in case couldn't fetch segment size from headers
        if not self.seg.size:
            self.seg.size = self.seg.current_size
        # print(self.headers)

        log('downloaded segment: ', self.seg.basename, self.seg.range, format_bytes(self.seg.size), '- worker', self.tag, log_level=2)

    def set_options(self):

        # set general curl options

        # don't accept compressed contents
        self.d.http_headers['Accept-Encoding'] = '*;q=0'

        set_curl_options(self.c, http_headers=self.d.http_headers)

        self.c.setopt(pycurl.URL, self.seg.url)

        range_ = self.resume_range or self.seg.range
        self.requested_range = list(range_) if range_ else None
        if range_:
            self.c.setopt(pycurl.RANGE, f'{range_[0]}-{range_[1]}')  # download segment only not the whole file

        self.c.setopt(pycurl.NOPROGRESS, 0)  # will use a progress function

        # set speed limit selected by user
        self.c.setopt(pycurl.MAX_RECV_SPEED_LARGE, self.speed_limit)  # cap download speed to n bytes/sec, 0=disabled

        # verbose
        self.c.setopt(pycurl.VERBOSE, 0)

        # call back functions
        self.c.setopt(pycurl.HEADERFUNCTION, self.header_callback)
        self.c.setopt(pycurl.WRITEFUNCTION, self.write)
        self.c.setopt(pycurl.XFERINFOFUNCTION, self.progress)

        # set minimum speed and timeout, abort if download speed slower than n byte/sec during n seconds
        if self.minimum_speed:
            self.c.setopt(pycurl.LOW_SPEED_LIMIT, self.minimum_speed)

        if self.timeout:
            self.c.setopt(pycurl.LOW_SPEED_TIME, self.timeout)

    def header_callback(self, header_line):
        header_line = header_line.decode('iso-8859-1')
        header_line = header_line.lower()

        if header_line.startswith('http/'):
            # new response status line (also happens on redirects)
            self.headers = {}
            self.server_range_start = None
            try:
                self.status_code = int(header_line.split()[1])
                self.http_error = self.status_code >= 400
            except (IndexError, ValueError):
                self.status_code = 0
                self.http_error = False
            return

        if ':' not in header_line:
            return

        name, value = header_line.split(':', 1)
        name = name.strip()
        value = value.strip()
        self.headers[name] = value

        if name == 'content-range':
            # example: "bytes 100-500/40772008"
            try:
                units, rng = value.split(None, 1)
                if units == 'bytes':
                    self.server_range_start = int(rng.split('-', 1)[0])
            except (ValueError, IndexError):
                self.server_range_start = None

        # update segment size if not available; never trust an error page's
        # content-length as the media segment's expected size
        if not self.seg.size and name == 'content-length' and not self.http_error:
            if self.status_code in (0, 200, 206):
                try:
                    self.seg.size = int(value)

                    seg = self.seg
                    if seg.size and len(self.d.segments) == 1:
                        if all([x not in self.d.subtype_list for x in ('hls', 'fragmented')]) and not seg.range:
                            seg.range = [0, seg.size - 1]
                    # print('self.seg.size = ', self.seg.size)
                except:
                    pass

    def progress(self, *args):
        """it receives progress from curl and can be used as a kill switch
        Returning a non-zero value from this callback will cause curl to abort the transfer
        """

        # check termination by user
        if self.d.status != Status.downloading:
            return -1  # abort

        if self.headers and self.headers.get('content-range') and self.print_headers:
            range_ = self.resume_range or self.seg.range
            log('Seg', self.seg.basename, 'range:', range_, 'server headers, range, size',
                self.headers.get('content-range'), self.headers.get('content-length'), log_level=3)
            self.print_headers = False

    def report_error(self, description='unspecified error'):
        # report server error to thread manager, to dynamically control connections number
        q = getattr(self.d, 'error_q', None)
        if q is None:
            q = error_q
        q.put(description)

    def report_download(self, value):
        """report downloaded to DownloadItem"""
        if isinstance(value, (int, float)):
            self.d.downloaded += value
            self.seg.down_bytes += value

    def run(self):
        try:
            self.transfer_ok = False

            # check if file completed before and exit
            if self.seg.downloaded:
                raise Exception('completed before')

            if not self.seg.url:
                log('Seg', self.seg.basename, 'segment has no valid url', '- worker', {self.tag}, log_level=2)
                raise Exception('invalid url')

            # set options
            self.set_options()

            # make sure target directory exist
            target_directory = os.path.dirname(self.seg.name)
            if not os.path.isdir(target_directory):
                os.makedirs(target_directory)  # it will also create any intermediate folders in the given path

            # open segment file
            self.file = open(self.seg.name, self.mode, buffering=0)

            # Main Libcurl operation
            self.c.perform()

            # get response code and check for connection errors
            response_code = self.c.getinfo(pycurl.RESPONSE_CODE)
            if self.http_error or self.status_code >= 400 or response_code in range(400, 600):
                code = self.status_code if self.status_code >= 400 else response_code
                log('Seg', self.seg.basename, 'server refuse connection', code, translate_server_code(code),
                    'content type:', self.headers.get('content-type'), log_level=3)

                # send error to thread manager, it will reduce connections number to fix this error
                self.report_error(f'server refuse connection: {code}, {translate_server_code(code)}')
                self.transfer_ok = False
            elif self.d.status != Status.downloading:
                self.transfer_ok = False
            else:
                self.transfer_ok = True

        except Exception as e:
            self.transfer_ok = False
            if self.http_error:
                code = self.status_code or 0
                log('Seg', self.seg.basename, 'server refuse connection', code, translate_server_code(code),
                    log_level=3)
                self.report_error(f'server refuse connection: {code}, {translate_server_code(code)}')
            # this error generated when user cancel download, or write function abort
            elif '23' in repr(e) or '42' in repr(e):  # ('Failed writing body', 'Callback aborted')
                error = f'terminated'
                log('Seg', self.seg.basename, error, 'worker', self.tag, log_level=3)
            else:
                error = repr(e)
                log('Seg', self.seg.basename, '- worker', self.tag, 'quitting ...', error, log_level=3)

                # report server error to thread manager
                self.report_error(repr(e))

        finally:
            # report download
            self.report_download(self.buffer)
            self.buffer = 0

            # close segment file handle
            if self.file:
                self.file.close()

            # check if download completed
            completed = self.verify()
            if completed:
                self.report_completed()
            else:
                # if segment not fully downloaded send it back to thread manager to try again
                self.report_not_completed()

                # put back to jobs queue to try again
                q = getattr(self.d, 'jobs_q', None)
                if q is None:
                    q = jobs_q
                q.put(self.seg)

            # remove segment lock
            self.seg.locked = False

    def write(self, data):
        """write to file"""

        quit_flag = False

        # response headers indicated an HTTP error; discard body
        if self.http_error:
            return -1  # abort

        content_type = self.headers.get('content-type')
        if content_type and 'text/html' in content_type:
            # some video encryption keys has content-type 'text/html'
            try:
                decoded_data = data.decode('utf-8').lower()
                if not self.d.accept_html and ('<html' in decoded_data or '<!doctype html' in decoded_data):
                    log('Seg', self.seg.basename, '- worker', self.tag, 'received html contents, aborting', log_level=3)

                    log('=' * 20, data, '=' * 20, sep='\n', start='', log_level=3)

                    # report server error to thread manager
                    self.report_error('received html contents')

                    return -1  # abort
            except Exception as e:
                pass
                # log('worker:', e)

        # check if we getting over sized
        if self.seg.size > 0:
            oversize = self.seg.current_size + len(data) - self.seg.size
            if oversize > 0:
                if oversize >= len(data):
                    data = b''
                else:
                    data = data[:-oversize]
                quit_flag = True

                # Dynamic segmentation can shrink an active segment's range
                # while its worker is still receiving the original (larger)
                # byte range. Reaching the new size is then a successful
                # completion, not an interrupted transfer.
                if self.seg.range and self.requested_range and not self.http_error:
                    req_start, req_end = self.requested_range
                    new_start, new_end = self.seg.range
                    if new_start <= req_start <= new_end and req_end > new_end:
                        if self.status_code == 206 and self.server_range_start == req_start:
                            self.stop_at_size = True
                        elif req_start == 0 and self.status_code == 206 \
                                and self.server_range_start in (None, 0):
                            self.stop_at_size = True

        # write to file
        self.file.write(data)

        self.buffer += len(data)

        # report to download item
        if time.time() - self.timer1 >= 1:
            self.timer1 = time.time()
            self.report_download(self.buffer)
            self.buffer = 0

        if quit_flag:
            return -1  # abort



