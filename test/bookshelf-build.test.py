"""Data-driven additions must not leak unverified links or require copied pages."""
import copy
import sys
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bookshelf_build import load_catalog, collection, detail


class BookshelfBuildTests(unittest.TestCase):
    def test_second_book_and_draft(self):
        catalog = load_catalog()
        second = copy.deepcopy(catalog['books'][0])
        second.update(slug='test-second-volume', title='A second & different book', status='draft', featured=False)
        second['purchaseLinks'] = [{'store': 'ร้านที่ยังตรวจไม่ได้', 'format': 'ฉบับพิมพ์', 'url': None, 'affiliate': False}]
        catalog['books'].append(second)
        draft = collection(catalog)
        self.assertIn('A second &amp; different book', draft)
        self.assertIn('กำลังเรียบเรียง', draft)
        self.assertNotIn('href="books/test-second-volume.html"', draft)
        second['status'] = 'ready'
        self.assertIn('href="books/test-second-volume.html"', collection(catalog))
        page = detail(second)
        self.assertIn('/books/test-second-volume.html', page)
        self.assertIn('ลิงก์ซื้อกำลังตรวจสอบ', page)
        self.assertNotIn('href="None"', page)
        self.assertNotIn('class="bs-purchase-rows"><a', page)

    def test_affiliate_disclosure(self):
        book = copy.deepcopy(load_catalog()['books'][0])
        book['purchaseLinks'][0]['affiliate'] = True
        book['affiliateDisclosure'] = 'ลิงก์บางรายการอาจเป็น affiliate link ซึ่งช่วยสนับสนุนการทำเว็บไซต์ โดยไม่มีค่าใช้จ่ายเพิ่มสำหรับผู้อ่าน'
        page = detail(book)
        self.assertIn('noopener noreferrer sponsored', page)
        self.assertIn(book['affiliateDisclosure'], page)
        self.assertNotIn('ลิงก์ปกติ ไม่มี affiliate', page)

    def test_author_only_recommended_book_with_scoreboard(self):
        catalog = load_catalog()
        book = next(b for b in catalog['books'] if b.get('recommendedBy') and not b['editor'])
        page = detail(book)
        self.assertIn(f'By {book["author"]}', page.replace('&#x27;', "'"))
        self.assertNotIn('Edited by', page)
        self.assertIn('class="bs-recommend"', page)
        self.assertIn('แนะนำโดย <span lang="en">' + book['recommendedBy']['name'], collection(catalog))
        board = next(block for chapter in book['chapters'] for block in chapter['blocks'] if block['type'] == 'scoreboard')
        self.assertEqual(page.count('<li style="--bar:'), len(board['items']))
        anchors = [part.split('"')[0] for part in page.split('id="tendency-')[1:]]
        self.assertEqual(len(anchors), len(set(anchors)), 'tendency anchors must stay unique across lists')

    def test_scoreboard_values_with_cents(self):
        catalog = load_catalog()
        book = next(b for b in catalog['books'] if any(block['type'] == 'scoreboard' and any(isinstance(item['value'], float) for item in block['items']) for chapter in b['chapters'] for block in chapter['blocks']))
        page = detail(book)
        board = next(block for chapter in book['chapters'] for block in chapter['blocks'] if block['type'] == 'scoreboard')
        for item in board['items']:
            shown = f'${item["value"]:,}' if isinstance(item['value'], int) else f'${item["value"]:,.2f}'
            self.assertIn(f'<strong>{shown}</strong>', page)
        self.assertNotRegex(page, r'<strong>\$\d+\.\d</strong>', 'a dollar value must not render with one decimal')

    def test_timeline_links_and_chip_name(self):
        catalog = load_catalog()
        book = next(b for b in catalog['books'] if any(block['type'] == 'timeline' for chapter in b['chapters'] for block in chapter['blocks']))
        page = detail(book)
        timeline = next(block for chapter in book['chapters'] for block in chapter['blocks'] if block['type'] == 'timeline')
        self.assertEqual(page.count('<span class="bs-time-year">'), len(timeline['items']))
        for item in timeline['items']:
            self.assertIn(f'id="{item["href"].lstrip("#")}"', page)
        chip = book['recommendedBy'].get('chipName', book['recommendedBy']['name'])
        self.assertIn('แนะนำโดย <span lang="en">' + chip.replace('&', '&amp;'), collection(catalog))
        self.assertIn(book['recommendedBy']['name'], page)


    def test_checklist_links_to_numbered_items(self):
        catalog = load_catalog()
        book = next(b for b in catalog['books'] if any(block['type'] == 'checklist' for chapter in b['chapters'] for block in chapter['blocks']))
        page = detail(book)
        checklist = next(block for chapter in book['chapters'] for block in chapter['blocks'] if block['type'] == 'checklist')
        items = [item for group in checklist['groups'] for item in group['items']]
        self.assertEqual(page.count('<span class="bs-check-num">'), len(items))
        self.assertEqual(page.count('class="bs-check-group"'), len(checklist['groups']))
        for item in items:
            self.assertIn(f'href="{item["href"]}"', page)
            self.assertIn(f'id="{item["href"].lstrip("#")}"', page)

if __name__ == '__main__':
    unittest.main()
