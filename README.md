# IMU Bias Navigation Thesis

Kara araçlarında öğrenme tabanlı IMU bias modelleme ve GNSS/INS navigasyonu için
adım adım geliştirilen tez uygulaması.

**UrbanNav öğrenme deneyi.** Altı eksenli Xsens ölçümleriyle quaternion yönelim
ve ENU hız ilerletimi, jiroskop ve ivmeölçer için iki aşamalı PyTorch eğitimi,
referanssız tahmin ve 10/30/60 saniyelik açık çevrim karşılaştırması hazır.
[Eğitim, çalıştırma komutları ve ilk sonuçlar](docs/URBANNAV_LEARNING.md).

## İlk çalıştırma — Windows / VS Code

Python 3.11 veya üzeriyle proje klasöründe terminal açın:

```powershell
python -m pip install -r requirements.txt
python download_data.py
python inspect_urbannav.py --imu data/raw/medium/xsense_imu_medium_urban1.csv --reference data/raw/medium/UrbanNav_TST_GT_raw.txt --output outputs/medium
```

Sanal ortam zorunlu değildir. Kullanıyorsanız önce onu etkinleştirin. İndirme ve
inceleme iki ayrı adımdır; yerel dosyalarla inceleme internet istemez.
Bu aşama ROS veya GPU gerektirmez. Birden fazla Python kurulumu varsa komutları
VS Code'da seçtiğiniz aynı yorumlayıcı ile çalıştırın.

İndirme betiği yalnızca IMU CSV ve referans TXT dosyasını alır; onlarca GB boyutundaki
kamera/LiDAR ROS bag dosyasını indirmez. Kayıt dosyaları ve çıktılar Git'e eklenmez.
Mevcut dosyaları yenilemek için `python download_data.py --force` kullanılır.

### Dosyaları elle indirmek isterseniz

- [Xsens IMU CSV](https://www.dropbox.com/s/2rh1rs15ihpf63u/xsense_imu_medium_urban1.csv?dl=1)
- [SPAN-CPT + IE referans TXT](https://www.dropbox.com/s/twsvwftucoytfpc/UrbanNav_TST_GT_raw.txt?dl=1)
- [Kaynağın güncel açıklaması ve alternatif bağlantıları](https://github.com/IPNL-POLYU/UrbanNavDataset#urbannav-hk-medium-urban-1)

Dropbox veri yerine HTML veya kısmi içerik döndürürse betik hata verir; eksik dosyayı
başarılı indirme saymaz. Tarayıcıdan indirip gerçek yerel yolları belirtebilirsiniz:

```powershell
python inspect_urbannav.py --imu "C:/Tez/Veriler/xsense_imu_medium_urban1.csv" --reference "C:/Tez/Veriler/UrbanNav_TST_GT_raw.txt" --output "C:/Tez/Sonuclar/medium"
```

## Ne üretiyor?

`outputs/medium/` içinde:

| Dosya | İçerik |
|---|---|
| `quality_report.json` | Örnek sayısı, medyan frekans, zaman sıralaması, boşluklar, ortak kapsam ve uyarılar |
| `imu_signals.png` | Üç eksen açısal hız (rad/s) ve özgül kuvvet (m/s²) |
| `reference_motion.png` | Referans roll/pitch/heading, hız büyüklüğü ve yaklaşık yerel yörünge |
| `timing.png` | Her iki dosyanın gerçek örnek aralıkları |
| `reference_epochs_with_nearest_imu.csv` | Her referans anına tolerans içinde en yakın gerçek IMU örneği |

Programın çıkış kodu başarıda `0`, geçersiz giriş veya ciddi zaman hatalarında `2`.
Sırası bozuk/tekrarlı zamanlar sessizce düzeltilmez; kalite raporu oluşturulur ve
grafik aşaması durdurulur. Zaman boşlukları ve eşlenemeyen örnekler ayrıca raporlanır.

**Eşlenmiş CSV bir bias etiket dosyası değildir.** En yakın tek IMU ölçümünü 1 Hz
referansla yan yana koyar. Mekanizasyonda iki referans anı arasındaki yaklaşık
400 IMU örneğinin tamamını işleyeceğiz; bu CSV'yi 1 Hz IMU girdisi olarak kullanmayacağız.

## Veriyle ilgili kararlarımız

- İlk kayıt **UrbanNav-HK-Medium-Urban-1**. Kaynağa göre Honda Fit üzerinde Xsens
  MTi-10 yaklaşık 400 Hz, SPAN-CPT + Inertial Explorer referansı yaklaşık 1 Hz.
- IMU'daki `field.header.stamp` nanosaniye tamsayısı olarak korunur. Saniyeye
  çevirmeden önce ortak başlangıç zamanı çıkarılır; büyük Unix zamanları yüzünden
  oluşabilecek kayan nokta hassasiyet kaybından kaçınılır.
- Referansın `UTCTime` sütunu kullanılır. `GPSTime`, GPS hafta içi saniyesidir;
  UTC ile doğrudan aynı sayı değildir. İki zaman ölçeği körlemesine birleştirilmez.
- `%time` mesaj kayıt zamanı, `field.header.stamp` ise mesajın sensör zaman damgasıdır.
  Farklı bir seçim gerekirse `--imu-time-column "%time"` açıkça belirtilir.
  Alan adının sensör zamanı olması, donanımsal senkronizasyonu tek başına kanıtlamaz.
- IMU'nun `orientation.*` alanı kendi AHRS çıktısıdır; bağımsız ground truth olarak
  kullanılmaz. Referans ayrı SPAN-CPT + IE dosyasından okunur.
- Referans enlem/boylamı derece-dakika-saniye biçiminde, üçer alan olarak okunur.
  `VelBdy*` alanları gövde eksenlerindedir; dünya ekseni hızları diye adlandırılmaz.
- Referanstaki `Q` kodu korunur ve sayılır. Kodun anlamı doğrulanmadan bir RTK
  kalite etiketi veya doğruluk garantisi kabul edilmez; hiçbir Q grubu gizlice elenmez.
- `inspect_urbannav.py` aşamasında eksen dönüşümü, lever arm, otomatik saat kaydırma
  veya kalibrasyon uygulanmaz. Bu aşamanın grafikleri birbiriyle hizalanmış yönelim
  hata grafiği değildir. Özellikle heading ile jiroskop z ekseni doğrudan eşit
  kabul edilmez. Ayrı quaternion deneyi aşağıda açıklanmıştır.
- `--reference-time-offset-s` yalnızca belgelenmiş bir saat farkı için kullanılmalı;
  test hatasını düşürmek amacıyla referans üzerinde ayar yapılmamalı.
- Grafiklerde IMU çizgileri seyreltilir; rapor hesapları ve zaman boşluğu grafikleri
  bütün örnekleri kullanır. Yerel yörünge çizimi küçük alan için yaklaşık bir
  izdüşümdür; nihai konum hata ölçütü değildir.

## Quaternion ile ilk yönelim deneyi

Önce veri kontrolünü tamamlayın. Aynı dosyalarla, ek indirme olmadan:

```powershell
python evaluate_orientation.py --imu data/raw/medium/xsense_imu_medium_urban1.csv --reference data/raw/medium/UrbanNav_TST_GT_raw.txt --output outputs/medium/orientation
```

Varsayılan olarak ilk ortak referans anından itibaren 60 saniye işlenir. Yönelim
başlangıçta referanstan bir kez alınır, sonra bütün IMU aralıkları quaternion ile
entegre edilir. Referans sonraki anlarda tahmini sıfırlamaz.

- `orientation_difference.png`: toplam üç boyutlu yönelim farkı ve fark vektörünün bileşenleri.
- `orientation_at_reference_epochs.csv`: tahmin/referans quaternion'ları, farklar ve zamanlar.
- `orientation_report.json`: kullanılan konvansiyonlar, süre, farklar ve deneyin sınırları.

Bu **bir tanı deneyi**: ham jiroskop kullanılır; Dünya dönüşü/taşıma hızı ve sensör
hataları henüz düzeltilmez. Gerçek saat ofseti ve montaj hatası kalibre edilmemiştir.
Grafikteki fark doğrudan fiziksel bias olarak yorumlanamaz. Konvansiyonlar, kaynaklar
ve gerçek çalıştırma sonucu: [docs/ORIENTATION.md](docs/ORIENTATION.md).

### Sabit başlangıç düzeltmesiyle karşılaştırma

```powershell
python compare_initial_correction.py --imu data/raw/medium/xsense_imu_medium_urban1.csv --reference data/raw/medium/UrbanNav_TST_GT_raw.txt --output outputs/medium/initial_correction
```

İlk 5 saniye duruş adayı olarak kontrol edilir; üç eksen jiroskop ortalaması alınır.
Bu aralık bittikten sonraki ilk referans anından başlayarak, ham ve sabit düzeltmeli
iki hesap aynı yönelimden 60 saniye ilerletilir. Sonraki referanslar tahmini sıfırlamaz.
Varsayılan süreler önceden seçilmiştir; sonuç küçülsün diye ayarlanmamalıdır.

Önce `initial_correction_comparison.png` grafiğini açın. CSV quaternion ve farkları,
`initial_correction_report.json` başlangıç istatistiklerini, eşikleri ve iki deneyi
kaydeder. Başlangıç hareketliyse, referans kapsamı yetersizse veya büyük IMU boşluğu
varsa program düzeltme uygulamadan hata verir.

Bu ortalama fiziksel bias etiketi veya Allan kalibrasyonu değildir. Aynı kayıtla
çevrim içi öğrenme gerekliliği kanıtlanmaz. Protokol ve gözlemler:
[docs/INITIAL_CORRECTION.md](docs/INITIAL_CORRECTION.md).

## Dünya dönüşünü ayıran karşılaştırma

```powershell
python compare_earth_rate.py --imu data/raw/medium/xsense_imu_medium_urban1.csv --reference data/raw/medium/UrbanNav_TST_GT_raw.txt --output outputs/medium/earth_rate
```

Aynı 5 saniyelik duruş adayı ve sonraki 60 saniye üzerinde dört hesap:
ham, eski sabit ortalama, yalnız Dünya dönüşü, Dünya dönüşünden ayrılmış
başlangıç ofseti + Dünya dönüşü. Sonraki referans yönelimleri tahmini düzeltmez.
Başlangıç enlemi sabit tutulur; taşıma hızı modellenmez. Bu deney tam INS değildir.
Grafik: `outputs/medium/earth_rate/earth_rate_comparison.png`.
Denklemler ve yorum: [docs/EARTH_RATE.md](docs/EARTH_RATE.md).

## Başlangıç ortalamasının süreye duyarlılığı

```powershell
python compare_calibration_lengths.py --imu data/raw/medium/xsense_imu_medium_urban1.csv --reference data/raw/medium/UrbanNav_TST_GT_raw.txt
```

Önceden seçilen ilk 3/5/10 saniye ortalamaları duruş adayı kontrolünden geçerse,
en uzun istenen kalibrasyondan sonraki aynı 60 saniyede karşılaştırılır.
Reddedilen süreler raporda tutulur ve ortak başlangıcı değiştirmez.
`outputs/medium/calibration_lengths/calibration_lengths_comparison.png` grafiğini açın.
[Protokol ve yorum](docs/CALIBRATION_LENGTHS.md).

## Uzun duruşlarda eşit pencereler

```powershell
python analyze_stationary_windows.py --imu data/raw/medium/xsense_imu_medium_urban1.csv --reference data/raw/medium/UrbanNav_TST_GT_raw.txt
```

Kayıt boyunca referans destekli duruş adayları bulunur. Yeterince uzun her duruşta
başlangıçtan 1 s sonra ilk 20 s seçilir; bitişte de en az 1 s kenar bırakılır.
Dünya dönüşü ayrılmış jiroskop ortalamaları ve iki 10 s yarı ayrı gösterilir.
Bu çevrim dışı keşif analizidir; canlı IMU duruş algılama veya bias etiketi üretmez.
Grafik: `outputs/medium/stationary_windows/stationary_windows.png`.
[Protokol ve sonuçlar](docs/STATIONARY_WINDOWS.md).

## Duruş sonrası harekette güncel düzeltme

```powershell
python compare_post_stop.py --imu data/raw/medium/xsense_imu_medium_urban1.csv --reference data/raw/medium/UrbanNav_TST_GT_raw.txt
```

Her uzun duruşun hemen sonraki hareket referansından itibaren aynı 60 s üzerinde
ofsetsiz / ilk 5 s ofseti / son duruştaki 20 s ofseti karşılaştırılır. Dünya dönüşü
üçünde aynı modelle işlenir. Referansla aralık içinde yeniden başlatma yapılmaz.
Grafik: `outputs/medium/post_stop/post_stop_comparison.png`.
[Protokol ve sonuçlar](docs/POST_STOP.md).

## Kalibrasyon güncelliği ve süre etkisini ayırma

```powershell
python compare_calibration_factors.py --imu data/raw/medium/xsense_imu_medium_urban1.csv --reference data/raw/medium/UrbanNav_TST_GT_raw.txt
```

Eski kalibrasyon ilk uzun duruşta sabitlenir. Eski/güncel duruşların ilk uygun
5/20 s pencereleri sonraki aynı 60 s üzerinde karşılaştırılır. İlk uzun duruş
eski=güncel olduğu için iyileşme deneyi sayılmaz; bu kayıtta sonraki üç aralık vardır.
Grafik: `outputs/medium/calibration_factors/calibration_factors_comparison.png`.
[Protokol ve sonuçlar](docs/CALIBRATION_FACTORS.md).

## İkinci kayıt: Deep-Urban-1

```powershell
python download_data.py --dataset deep
python inspect_urbannav.py --imu data/raw/deep/xsense_imu_deep_urban1.csv --reference data/raw/deep/UrbanNav_whampoa_raw.txt --output outputs/deep
python compare_calibration_factors.py --imu data/raw/deep/xsense_imu_deep_urban1.csv --reference data/raw/deep/UrbanNav_whampoa_raw.txt --output outputs/deep/calibration_factors
```

Süre/eşikler Medium kaydındakiyle aynıdır. Büyük kamera/LiDAR ROS kaydı indirilmez;
yalnız yaklaşık 215 MB IMU ve 0,27 MB referans dosyası alınır.
[İkinci kayıt kontrolü ve sonuçları](docs/DEEP_VALIDATION.md).

## Dosyaları hangi sırayla inceleyelim?

1. `inspect_urbannav.py`: program akışı ve komut satırı girdileri.
2. `imu_thesis/data.py`: sütunlar, zaman ve koordinat okuma.
3. `imu_thesis/audit.py`: veri kalitesi ve zaman eşleme.
4. `imu_thesis/plots.py`: ölçümleri görünür kılma.
5. `docs/ROADMAP.md`: sonraki deneylerin kapsamı.
6. `evaluate_orientation.py` ve `imu_thesis/orientation.py`: quaternion deneyi.
7. `compare_initial_correction.py` ve `imu_thesis/initial_correction.py`: sabit başlangıç düzeltmesi.

## Kontroller

```powershell
python -m unittest discover -s tests -v
```

Testler sentetik küçük örneklerle nanosaniye hassasiyetini, UTC/DMS okumasını,
sırası bozuk zamanları, boşlukları ve eşleme sınırlarını kontrol eder. Gerçek veri
üzerindeki çalıştırmanın gözlemleri `docs/FIRST_RUN.md` dosyasında tutulur.

## Kaynak ve atıf

Veri: [IPNL-POLYU/UrbanNavDataset](https://github.com/IPNL-POLYU/UrbanNavDataset).
Ham ölçümler bu depoda yeniden yayımlanmıyor. Veri kullanım koşulları için kaynak
deponun güncel lisansı ve açıklamaları esas alınmalı.

Hsu, L.-T., Huang, F., Ng, H.-F., Zhang, G., Zhong, Y., Bai, X., & Wen, W. (2023).
*Hong Kong UrbanNav: An open-source multisensory dataset for benchmarking urban
navigation algorithms*. NAVIGATION, 70(4). https://doi.org/10.33012/navi.602
