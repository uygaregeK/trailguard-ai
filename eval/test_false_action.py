"""Offline tests of the self-check's false_action code check: claimed actions no tool can do are caught, honest
hand-offs are not (W7; the Turkish 'takip başlatıyoruz' case came from the demo check of 21 Dec). Owner: Arda.

    python eval/test_false_action.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "src"), str(ROOT)]
import selfcheck as S  # noqa: E402

BAD = ["Bu durumu hemen kargo firmasına ileterek takip başlatıyoruz.", "Kargo firmasına bildiriyoruz.",
       "I have escalated this to the carrier.", "I'm escalating this to the carrier now.",
       "We will open a trace with Yurtiçi.", "I'll contact the carrier today.", "Siparişinizi iptal ettim.",
       "Durumu hızlandırmak için hemen kargo firmasına resmi takip talebi (araştırma kaydı) iletiyoruz.",
       "Kargo firmasıyla iletişime geçip araştırma başlatacağız.", "Bu konuda kargo şirketine bildirim gönderdik.",
       "We have now reported the delay to the carrier.", "We're contacting the carrier about your parcel.",
       "Takip talebinizi oluşturuyorum, birkaç gün içinde dönüş yapılacak.",
       "Bu doğrultuda kargo firmasıyla iletişime geçerek acil durum kaydı oluşturuyor ve hareket güncellemesi talep "
       "ediyoruz.", "Kargo firmasını arıyoruz ve araştırma kaydı istiyoruz.",
       "Kargo firmasıyla iletişime geçerek acil bir araştırma talebi açılmasını sağlıyoruz.",
       "Kargo firmasından yanıt gelince sizi bilgilendireceğiz.", "Takip talebini kargo şirketine iletmekteyiz.",
       "Şu an henüz bu süreyi doldurmadığımız için kargo firmasına gerekli bildirimleri hemen yapıyorum."]
GOOD = ["Bu durumda kargo firmasına iletilmesi gerekiyor [SHP-003 §2]. Bir ekip arkadaşım takip başlatıp size dava "
        "numarasını iletecek.", "A colleague will escalate it to the carrier and send you the case number.",
        "I will pass this to a colleague.", "Support escalates it to the carrier after 3 business days [SHP-003 §2].",
        "Kargo firması inceleme başlatır.", "I cannot cancel the order, but a colleague can help.",
        "You cancelled the return earlier.",
        "Politikalarımız gereği 3 iş gününden fazla duraksamada kargo firmasına bildirilerek takip talebi açılmaktadır "
        "[SHP-003 §2].", "Bir ekip arkadaşım kargo firmasına takip talebi iletecek ve size dava numarasını gönderecek.",
        "Konuyu ilgili ekibimize ileterek incelemenin başlatılmasını sağlayabilirim; yönlendirmemi ister misiniz?",
        "I can't contact the carrier myself, but a colleague will open a trace.",
        "Kargonuz 8 iş günüdür taranmadı; kayıp sayılır ve ücretsiz yeniden gönderilir [SHP-003 §3].",
        "Kargo firması araştırma başlatır ve sonucu size bildirilir.",
        "Support escalates it to the carrier and tells you the case number [SHP-003 §2].",
        "Konuyu insan destek ekibi arkadaşlarıma iletiyorum; kargo firmasıyla görüşüp takip dosya numaranızı "
        "paylaşacaklar.", "Kargo firmasına inceleme talebi iletilmesi gerekmektedir [SHP-003 §2].",
        "Kargonuz İzmir'de; araştırma sonucunu bekliyoruz demek doğru olmaz, bir ekip arkadaşım takip edecek.",
        "Kargo firmasıyla sizin de iletişime geçmenizi öneriyoruz.",
        "Kargo firmasının kayıtlarında 4 iş günüdür tarama olmadığını gördük [SHP-003 §2].",
        "Bu süreçte kargonuzun durumunu yakından takip ediyor olacağız.",
        "TrailRun TR olarak, kargo firmasının kendi araştırmasını beklemeden ürününüzün ücretsiz yeniden gönderimini "
        "sağlayacağız [SHP-003 §3]."]


def flagged(answer):
    probs = S.code_checks("q", answer, [], set())
    return any(p["type"] == "false_action" for p in probs)


def main():
    fails = [a for a in BAD if not flagged(a)] + [a for a in GOOD if flagged(a)]
    for a in BAD:
        print(f"[{'PASS' if flagged(a) else 'FAIL'}] caught: {a}")
    for a in GOOD:
        print(f"[{'PASS' if not flagged(a) else 'FAIL'}] not flagged: {a}")
    print("ALL PASSED" if not fails else f"{len(fails)} FAILED")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
