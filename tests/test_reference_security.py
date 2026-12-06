import io
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from embedding_service import EmbeddingService
from reference_service import ReferenceService

class ReferenceSecurityTests(unittest.TestCase):
    def setUp(self): self.embedding=EmbeddingService(enabled=False)
    def response(self,status=200,data=b'image',headers=None):
        r=Mock(status_code=status,ok=status<400,headers=headers or {})
        r.raw.read.return_value=data
        return r
    def test_pin_openverse_normalization(self):
        service=ReferenceService(sources='openverse')
        with patch.object(service,'_get_json',return_value={'results':[{'id':'1','title':'<b>Sun</b>', 'thumbnail':'https://api.openverse.org/v1/images/1/thumb/','foreign_landing_url':'https://example.org/1','license':'by','license_version':'4.0'}]}):
            item=service._search_openverse('sun')[0]
        self.assertEqual((item['ref_id'],item['title'],item['license'],item['source_rank']),('ov-1','Sun','CC BY 4.0',0))
    def test_forbidden_urls_never_call_network(self):
        for url in ('https://@images.pexels.com/x','http://images.pexels.com/x','https://127.0.0.1/x','https://169.254.169.254/x','https://localhost/x','https://images.pexels.com.evil.test/x','https://user:secret@images.pexels.com/x','file:///etc/passwd','https://images.pexels.com:444/x','https://[invalid','https://images.pexels.com/\nfoo'):
            with self.subTest(url=url),patch.object(self.embedding._session,'get') as get:
                self.assertIsNone(self.embedding._fetch_image(url))
                get.assert_not_called()
    def test_redirect_closed_and_not_followed(self):
        r=self.response(302)
        with patch.object(self.embedding._session,'get',return_value=r) as get:
            self.assertIsNone(self.embedding._fetch_image('https://i.ytimg.com/x'))
        self.assertFalse(get.call_args.kwargs['allow_redirects'])
        r.raw.read.assert_not_called();r.close.assert_called_once()
    def test_oversize_declared_closed_without_read(self):
        r=self.response(headers={'Content-Length':str(self.embedding.IMAGE_MAX_BYTES+1)})
        with patch.object(self.embedding._session,'get',return_value=r):
            self.assertIsNone(self.embedding._fetch_image('https://images.pexels.com/x'))
        r.raw.read.assert_not_called();r.close.assert_called_once()
    def test_actual_oversize_closed(self):
        r=self.response(data=b'x'*(self.embedding.IMAGE_MAX_BYTES+1))
        with patch.object(self.embedding._session,'get',return_value=r):
            self.assertIsNone(self.embedding._fetch_image('https://upload.wikimedia.org/x'))
        r.close.assert_called_once()
    def test_allowed_image_preserved_and_closed(self):
        r=self.response();sentinel=object()
        with patch.object(self.embedding._session,'get',return_value=r),patch.object(self.embedding,'_open_image',return_value=sentinel):
            self.assertIs(self.embedding._fetch_image('https://images.pexels.com/x'),sentinel)
        r.close.assert_called_once()
    def test_pixel_cap_prevents_load(self):
        image=Mock(size=(10000,10000))
        with patch('PIL.Image.open',return_value=image):
            self.assertIsNone(self.embedding._open_image(b'x'))
        image.load.assert_not_called()
    def test_small_image_decodes(self):
        from PIL import Image
        out=io.BytesIO();Image.new('RGB',(2,2)).save(out,format='PNG')
        decoded=self.embedding._open_image(out.getvalue())
        self.assertEqual(decoded.size,(2,2));decoded.close()
    def test_cache_credentials_isolated_and_errors_safe(self):
        s=ReferenceService(sources='youtube')
        with patch.object(s,'_search_youtube',side_effect=RuntimeError('https://example.com?key=secret')) as fetch:
            a=s.search('sun',youtube_key='one');s.search('sun',youtube_key='two')
        self.assertEqual(fetch.call_count,2)
        self.assertNotIn('secret',str(a));self.assertNotIn('https:',str(a['errors']))
        self.assertTrue(all('one' not in k and 'two' not in k for k in s._cache))
    def test_upstream_json_error_safe_closed(self):
        r=self.response(403);r.text='secret token'
        s=ReferenceService()
        with patch.object(s.session,'get',return_value=r):
            with self.assertRaises(RuntimeError) as caught: s._get_json(s.YOUTUBE_URL,{'key':'secret'})
        self.assertNotIn('secret',str(caught.exception));r.close.assert_called_once()

    def test_unsupported_thumbnail_skips_visual_encoding(self):
        with patch.object(self.embedding,'_ensure_model',return_value=object()), patch.object(self.embedding._session,'get') as get, patch.object(self.embedding,'_encode') as encode:
            self.assertEqual(self.embedding.embed_image_urls(['https://127.0.0.1/private']),[None])
        get.assert_not_called();encode.assert_not_called()
    def test_stream_failure_closes_response(self):
        r=self.response();r.raw.read.side_effect=RuntimeError('broken stream')
        with patch.object(self.embedding._session,'get',return_value=r):
            self.assertIsNone(self.embedding._fetch_image('https://i.ytimg.com/x'))
        r.close.assert_called_once()
    def test_all_exact_hosts_permitted(self):
        for host in ('api.openverse.org','upload.wikimedia.org','images.pexels.com','i.ytimg.com'):
            self.assertTrue(self.embedding._allowed_image_url('https://'+host+'/thumbnail'))

if __name__=='__main__': unittest.main()
