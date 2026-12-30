import copy,json,tempfile,sys,io
from pathlib import Path
from contextlib import redirect_stdout
from unittest import TestCase
from unittest.mock import Mock,patch
from test_phase1 import article,feed,response
import update_digest as digest
import review_release_dates as review


class IncrementalTests(TestCase):
    def test_rss_known_url_is_skipped_before_parsing_body(self):
        raw=feed(description='A long RSS body')
        with patch.object(digest.requests,'get',return_value=response(content=raw)),patch.object(digest,'classify_category',side_effect=AssertionError('old body parsed')):
            rows,error=digest.fetch_rss('Notebookcheck','https://example.org/feed',known_urls=[digest.norm_url(article()['url'])])
        self.assertIsNone(error);self.assertEqual(rows,[])

    def test_old_rss_date_is_not_reimported_after_article_rolloff(self):
        with patch.object(digest.requests,'get',return_value=response(content=feed())),patch.object(digest,'classify_category',side_effect=AssertionError('old body parsed')):
            rows,error=digest.fetch_rss('Notebookcheck','https://example.org/feed',not_before='2099-12-25')
        self.assertIsNone(error);self.assertEqual(rows,[])

    def test_existing_article_never_reaches_automatic_html_analysis(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);cache=root/'cache.json';version=root/'version.txt'
            old=article();old['retry']={'attempts':1,'next_at':'2026-01-01T00:00:00+00:00'}
            cache.write_text(json.dumps({'items':[old],'clusters':[]}),encoding='utf-8');version.write_text('30.12')
            argv=['update_digest.py','--cache-file',str(cache),'--version-file',str(version),'--output',str(root/'index.html')]
            with patch.object(sys,'argv',argv),patch.object(digest,'fetch_rss',return_value=([copy.deepcopy(old)],None)),patch.object(digest,'enrich_articles',return_value={'changed':0,'html_requests':0}) as enrich,patch.dict('os.environ',{'GEMINI_API_KEY':''}),redirect_stdout(io.StringIO()):
                self.assertEqual(digest.main(),0)
            self.assertEqual(enrich.call_args.args[0],[])


def product(name='Example Widget',**extra):
    return dict(name=name,stage='upcoming',stage_time='预计2027-01（未官宣）',verification_status='已核验',
                verification_sources=[{'url':'https://example.org/widget'}],**extra)


class DailyReleaseReviewTests(TestCase):
    def test_all_upcoming_including_verified_checked_and_same_day_reused(self):
        records={'a:widget':product()};original=copy.deepcopy(records)
        get=Mock(return_value=Mock(status_code=200,content=('<article><p>Example Widget will launch on January 6, 2027.</p>'+('<p>Product information.</p>'*10)+'</article>').encode(),headers={'ETag':'v1'}))
        first,counts=review.review(records,day='2026-12-30',get=get,workers=1)
        self.assertEqual(counts['checked'],1);self.assertTrue(first['models']['a:widget']['date_clues'])
        second,counts=review.review(records,first,day='2026-12-30',get=get,workers=1)
        self.assertEqual(first,second);self.assertEqual(counts['requests'],0);self.assertEqual(get.call_count,1)
        self.assertEqual(records,original)
        get.return_value=Mock(status_code=304)
        third,counts=review.review(records,second,day='2026-12-31',get=get,workers=1)
        self.assertEqual(counts['checked'],1);self.assertEqual(get.call_args.kwargs['headers']['If-None-Match'],'v1')
        self.assertEqual(third['models']['a:widget']['date_clues'],first['models']['a:widget']['date_clues'])

    def test_shared_sources_are_requested_once_and_non_upcoming_excluded(self):
        records={'a:widget':product(),'b:widget':product('Other Widget'),'c:old':dict(product('Old Widget'),stage='just_released')}
        get=Mock(return_value=Mock(status_code=403))
        state,counts=review.review(records,day='2026-12-30',get=get,workers=1)
        self.assertEqual(counts['models'],2);self.assertEqual(get.call_count,1)
        self.assertTrue(all(p['status']=='unavailable' for p in state['models'].values()))
        self.assertTrue(all(p['maintained_stage_time']=='预计2027-01（未官宣）' for p in state['models'].values()))

    def test_publication_timestamp_never_becomes_release_date(self):
        text='Example Widget published on December 30, 2026. The manufacturer has not announced a launch date.'
        self.assertEqual(review.date_clues(product(),text,'2026-12-30'),[])
        clues=review.date_clues(product(), 'Example Widget将于1月6日发布。','2026-12-30')
        self.assertTrue(any('原文未注明年份' in c for c in clues))
        self.assertEqual(review.date_clues(product(), 'Example Widget Pro将于1月6日发布。','2026-12-30'),[])

    def test_existing_partial_day_does_not_downgrade_a_verified_full_date(self):
        self.assertTrue(review.already_maintained('预计 1月4日（原文未注明年份）','2027-01-04 14:30 中国发布'))
        self.assertFalse(review.already_maintained('预计 2028-01-04','2027-01-04 中国发布'))
        self.assertTrue(review.already_maintained('预计 CES 2027（未官宣）','CES2027展示；开售日未公布'))
