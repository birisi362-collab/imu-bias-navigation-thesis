# UrbanNav üzerinde jiroskop ve ivmeölçer düzeltmesi

Bu deney, bir kara aracında geçmiş IMU verisinden öğrenilen düzeltmelerin kısa süreli yönelim ve hız hesabına ne kattığını ölçer. İlk eğitim ve doğrulama gerçek sürüşlerle tamamlandı. Girdi Xsens’in üç açısal hız ve üç özgül kuvvet kanalıdır. Model her saniye gövde eksenlerinde üç jiroskop (rad/s) ve üç ivmeölçer (m/s²) düzeltmesi üretir. Bu değerler izleyen saniyedeki ölçümlerden bir kez çıkarılır.

## Çalıştırma

Python 3.11 veya 3.12 ve CPU yeterli. Aşağıdaki komutları depo kökünde çalıştırın. Veri zaten indirildiyse ilgili indirme satırını atlayın. Model paketindeki `models.pt` dosyasıyla doğrudan evaluate veya predict adımına geçilebilir. Örnekte paket `outputs/pilot/` altına açılmıştır. Yeni bir eğitim koşusu için henüz var olmayan bir çıktı dizini seçin.

```powershell
python -m pip install -r requirements-learning.txt
python download_data.py --dataset deep
python download_data.py --dataset harsh
python download_data.py --dataset medium
python train_urbannav.py train --output outputs/pilot
python train_urbannav.py evaluate --checkpoint outputs/pilot/models.pt --record medium --output outputs/medium_tekrar
python train_urbannav.py predict --checkpoint outputs/pilot/models.pt --imu data/raw/medium/xsense_imu_medium_urban1.csv --output outputs/medium_sadece_imu
python -m unittest discover -s tests -v
```

Az kaynakla ilk deneme için eğitim komutuna `--train-records deep --epochs 2` eklenebilir. Bu seçenek yeni bir model verir. Yayımlanan pilotun ayarı iki eğitim kaydı ve aşama başına 12 epoch'tur. İsteğe bağlı `--data-root` eğitim ve değerlendirmede farklı bir veri dizini seçer.

| Kayıt | Deneydeki rolü | Kullanılabilen 1 s örnek |
|---|---|---:|
| Deep / Whampoa | Eğitim | 1.534 |
| Harsh / Mong Kok | Eğitim, yalnız yayımlanan kısmi referansın kapsadığı bölüm | 2.311 |
| Medium / Tsim Sha Tsui | Ağırlık seçimi ve pilot doğrulama | 783 |
| Tunnel | Yöntem ve karar ölçütleri dondurulduktan sonra ayrılmış test | Pilotta puanlanmadı |

## Bir örneğin nasıl işlendiği

1. Zaman, `field.header.stamp` ve SPAN/IE UTC alanından tam sayı nanosaniye olarak okunur. Yaklaşık 400 Hz IMU hızı ve özgül kuvvet, örneklerin temsil ettiği gerçek sürelerle ağırlıklandırılıp 25 ms aralıklara toplanır (sıfırıncı dereceden tutma). Başlangıçta 2 saniye tam geçmiş gerekir. Saat sırası bozuksa işlem durur. Eksik referans saniyesi, kapsam dışı zaman veya 20 ms'yi aşan IMU boşluğu içeren örnekler atılır.
2. Ağın gördüğü `[t−2, t)` aralığı toplam 80 × 6 değerdir. Ağın çıktısı `[t, t+1)` aralığında kullanılır. Gelecekteki IMU ve referans bu çıktının girdisine girmez. Altı kanalın ortalaması ve ölçeği yalnız eğitim sürüşlerinden hesaplanır.
3. İki ayrı küçük 1B CNN kullanılır. Her biri 16 kanallı iki konvolüsyon, ortalama havuzlama ve üç çıkış içerir. Başlangıç düzeltmesi sıfırdır. Jiroskop çıkışı eksen başına ±0,01 rad/s, ivmeölçer çıkışı ±0,3 m/s² ile sınırlıdır. İlk aşamada jiroskop ağı bir saniyelik son yönelim hatasıyla eğitilir. Seçilen jiroskop ağı sabitlenir, ikinci aşamada ivmeölçer ağı hız vektörü hatasıyla eğitilir. İki hedef de SPAN-CPT/IE navigasyon çözümünden gelir. Düzeltmeler fiziksel bias, montaj, zamanlama ve modellenmeyen hareket etkilerini birlikte içerebilir.
4. Mekanizasyon gövdeden ENU’ya Hamilton quaternion, Dünya dönüşü, enlem/yüksekliğe bağlı normal gravite ve Coriolis terimi kullanır. Özgül kuvvet her adımın orta yöneliminde ENU’ya döndürülür. Yerel çerçeve sabittir ve taşıma açısal hızı ihmal edilir. Bu pilotun çıktıları yönelim ve hızdır. Konum, GNSS ölçüm güncellemesi ve ESKF bu deneyin dışındadır.
5. Eğitimde her bir saniyenin ilk yönelimi ve hızı referanstan alınır. Değerlendirmede 10, 30 veya 60 saniyelik her pencere yalnız başlangıçta referansla başlatılır. Bütün yöntemler aynı başlangıçları alır. Ara saniyelerde yönelim veya hız referansla güncellenmez. Her süre için pencereler kendi içinde çakışmaz. Pencere sonundaki 3B yönelim farkı, sarmalanmış heading farkı ve 3B hız hatası için medyan, yüzde 90 dilimi ve RMS kaydedilir. Her süreye ait 78, 26 ve 13 pencere aynı doğrulama sürüşünden gelir.
6. Sabit klasik düzeltme, eğitim kayıt sırasındaki ilk uygun 5 saniyelik duruştan bir kez hesaplanır. Eşikler 0,05 m/s hız ve 0,1° yönelim sapmasıdır. Dururken beklenen Dünya dönüşü ve özgül kuvvet çıkarılır. Validasyonda duruş aranmaz. Basit öğrenen karşılaştırma modeli, geçmiş altı kanalın ortalamasına doğrusal dönüşüm ve aynı çıkış sınırlarını uygular. Eğitimde Adam, 0,003 öğrenme oranı, 128 örneklik mini gruplar, Huber tipi kayıp ve seed 42 kullanıldı. Her aşamanın ağırlığı en düşük Medium doğrulama kaybından seçildi. CNN için seçilen epoch jiroskopta 7, ivmeölçerde 3 oldu.

## Gerçek pilot sonuçları

Medium kaydında pencere sonu medyanları. Yönelim tam üç boyutlu açısal farktır. Hız hatası ENU vektörleri arasındaki farkın normudur.

| Yöntem | 10 s hız (m/s) | 30 s hız (m/s) | 60 s hız (m/s) | 60 s yönelim (°) |
|---|---:|---:|---:|---:|
| Ham IMU | 1,014 | 7,501 | 25,783 | 10,258 |
| Sabit klasik kalibrasyon | 0,288 | 2,190 | 6,432 | 3,283 |
| Basit öğrenen model, iki sensör | 0,271 | 2,046 | 7,407 | 1,875 |
| CNN yalnız jiroskop | 0,445 | 2,257 | 6,703 | 1,579 |
| CNN jiroskop + sabit ivmeölçer | 0,277 | 1,887 | 6,275 | 1,579 |
| CNN yalnız ivmeölçer | 0,813 | 6,932 | 24,937 | 10,258 |
| CNN iki sensör | 0,271 | 1,860 | 6,236 | 1,579 |

Jiroskop CNN'i aynı tutulduğunda öğrenilen ivmeölçer düzeltmesi 60 saniyede sabit ivmeölçer düzeltmesinden 13 pencerenin 11'inde daha düşük hız hatası verdi. İki yöntemin medyanları arasındaki fark 0,039 m/s. Jiroskopa hiç ivmeölçer düzeltmesi eklenmeyen karşılaştırmadaki fark 0,467 m/s. Bu ayrım ivmeölçer kalibrasyonunun toplam etkisi ile öğrenmenin ek katkısını görmeyi sağlar. Tek doğrulama sürüşü ve ortak eğitim donanımı, iyileşmenin yeni bir sensöre aktarılacağını göstermeye yetmez.

## Zaman, eksen ve referans noktası

Referansın gövde hızı, gövdeden ENU’ya yönelimle döndürülür. Bağımsız bir sayısal kontrol için iki referans anı arasındaki yatay konum değişimi, referans hızlarının trapez ortalamasıyla karşılaştırılır. Medyan fark Deep, Harsh ve Medium için sırasıyla 0,021, 0,006 ve 0,028 m/s'dir. Bu kontrol referansın hız/konum eksen tutarlılığını sınar. Xsens ile SPAN arasındaki artık saat ya da montaj hatasını ölçmez. Kaynak kalite kodlarının dağılımı saklanır. Bu pilotta kalite koduna göre saha seçimi yapılmadı.

Medium montaj dosyasında Xsens gövdesinden SPAN merkezine 0,14 m yukarı öteleme verilir. IE dışa aktarımındaki hız noktası kesinleşmediği için pilotta öteleme sıfır alındı. Eğer hız SPAN merkezinde tanımlıysa, hızın dönmeden kaynaklanan kısmı `R(ω × r)` çıkarılarak Xsens merkezine taşınır. Aynı ağırlıklarla yapılan duyarlılık kontrolünde 60 s çift CNN medyan hız hatası 6,236 yerine 6,228 m/s çıktı. Eğitim veya değerlendirme sırasında referans noktası açıkça seçilebilir.

```powershell
python train_urbannav.py evaluate --checkpoint outputs/pilot/models.pt --record medium --span-offset-m 0 0 0.14 --output outputs/medium_span
```

[UrbanNav Medium montajı](https://github.com/IPNL-POLYU/UrbanNavDataset/blob/master/UrbanNav-HK-Medium-Urban-1/extrinsic.yaml) · [Projede kullanılan eksen ve zaman konvansiyonları](ORIENTATION.md)

## Çıktıları kullanma

- `models.pt` iki modelin ağırlıkları, eğitimde belirlenen normalizasyon, klasik ofsetler ve deney ayarlarını içerir.
- `corrections.csv` CNN'in her zaman damgasındaki altı düzeltmesini verir. `predict` aynı sütunları yalnız Xsens IMU CSV ile hesaplar. Son tahmin için henüz izleyen saniyenin referansı veya IMU'su gerekli değildir. STIM300 ile kullanıma geçerken zaman ve birimler aynı okuyucu şemasına dönüştürülmeli, eksenler kontrol edilmeli ve başarı ayrıca ölçülmelidir.
- `windows.csv` aynı başlangıçtaki yöntemleri tek tek karşılaştırmaya, `summary.csv` medyan, yüzde 90 dilimi ve RMS okumaya yarar. `metrics.png` sunum için medyan hata eğrileridir.
- `training.csv` iki aşamanın eğitim/doğrulama kayıplarını ve seçilen epoch'ları, `config.json` deney ayarlarını, `audit.json` kullanılan kayıtların kapsamı, veri boşlukları ve indirilen dosyaların manifestini verir.
- Ayrılan Tunnel kaydı için yöntem dondurulduğunda `python download_data.py --dataset tunnel` ve ardından `python train_urbannav.py evaluate --checkpoint outputs/pilot/models.pt --record tunnel --output outputs/tunnel_test` kullanılabilir. Verinin indirilmesi sonuç üretmez.
