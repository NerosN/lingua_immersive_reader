"""Starter literary and graded passages in Spanish, Chinese, Arabic, and Japanese."""
from __future__ import annotations

SAMPLES = [
    {
        "id": "sample-es-quijote",
        "lang": "es",
        "title": "El ingenioso hidalgo — Apertura",
        "author": "Miguel de Cervantes (Adaptado)",
        "level": "B1",
        "text": (
            "En un lugar de la Mancha, de cuyo nombre no quiero acordarme, vivía hace mucho tiempo un hidalgo "
            "de los de lanza en astillero y rocín flaco. Pasaba las noches leyendo libros de caballerías con "
            "tanta afición que casi se olvidó del cuidado de su hacienda.\n\n"
            "Cuando amanecía, se levantaba entusiasmado, imaginaba batallas lejanas y pensaba que el mundo "
            "necesitaba un caballero valiente. Así decidió limpiar las viejas armas de sus bisabuelos, ensillar "
            "a su caballo Rocinante y salir en busca de aventuras.\n\n"
            "Si hubieras estado allí aquella mañana de verano, habrías visto su sonrisa tranquila mientras "
            "cabalgaba hacia el horizonte dorado."
        ),
    },
    {
        "id": "sample-fr-librairie",
        "lang": "fr",
        "title": "La Petite Librairie au Bord de la Seine",
        "author": "Lingua Original (Français)",
        "level": "A2–B1",
        "text": (
            "Chaque automne, lorsque la pluie tombait doucement sur les toits de Paris, Claire aimait entrer "
            "dans une petite librairie près de la Seine. Il y avait toujours une odeur de papier ancien et de café chaud.\n\n"
            "Un soir, elle découvrit un roman oublié sur la dernière étagère. En ouvrant les premières pages, "
            "elle se rendit compte que quelqu'un avait écrit des notes mystérieuses dans la marge, petit à petit, "
            "comme un journal secret.\n\n"
            "Tout à coup, la clochette de la porte sonna, et le vieux libraire lui sourit avec calme. "
            "« Ce livre attendait depuis longtemps quelqu'un qui saurait l'écouter », dit-il simplement."
        ),
    },
    {
        "id": "sample-la-gallia",
        "lang": "la",
        "title": "Commentāriī dē Bellō Gallicō — Liber I",
        "author": "Gāius Iūlius Caesar",
        "level": "Intermediate",
        "text": (
            "Gallia est omnis dīvīsa in partēs trēs, quārum ūnam incolunt Belgae, aliam Aquītānī, "
            "tertiam quī ipsōrum linguā Celtae, nostrā Gallī appellantur. Hī omnēs linguā, īnstitūtīs, "
            "lēgibus inter sē differunt.\n\n"
            "Hōrum omnium fortissimī sunt Belgae, proptereā quod ā cultū atque hūmānitāte prōvinciae "
            "longissimē absunt, proximīque sunt Germānīs, quī trāns Rhēnum incolunt, quibuscum continenter bellum gerunt.\n\n"
            "Quā dē causā Helvētiī quoque reliquōs Gallōs virtūte praecēdunt, quod ferē cotīdiānīs proeliīs "
            "cum Germānīs contendunt, cum aut suīs fīnibus eōs prohibent aut ipsī in eōrum fīnibus bellum gerunt."
        ),
    },
    {
        "id": "sample-zh-teahouse",
        "lang": "zh",
        "title": "雨天的茶馆 (The Rainy-Day Teahouse)",
        "author": "Lingua Original",
        "level": "HSK 3–4",
        "text": (
            "今天下午突然下起了大雨，我把伞忘在家里了，只好跑进街角的一家老茶馆。茶馆里很安静，空气中飘着淡淡的茉莉花茶香味。\n\n"
            "一位老爷爷正坐在窗边看书，他看见我浑身湿透了，就热情地给我倒了一杯热茶。我喝了一口，觉得心里暖和极了。\n\n"
            "虽然外面的雨越下越大，但是我们一边喝茶，一边聊着各自喜欢的书。因为这场突如其来的雨，我度过了一个非常难忘的下午。"
        ),
    },
    {
        "id": "sample-ja-botchan",
        "lang": "ja",
        "title": "静かな図書館の午後 (A Quiet Library Afternoon)",
        "author": "Lingua Original (inspired by Sōseki)",
        "level": "JLPT N4–N3",
        "text": (
            "秋の風が吹く静かな午後、私は古い図書館の窓際で一冊の小説を読んでいた。ページをめくるたびに、遠い昔の物語が目の前に広がっていくようだった。\n\n"
            "隣の席に座っていた学生は、熱心にノートを書きながら難しい漢字を調べていた。時々小さくため息をついていたけれど、最後まで諦めずに勉強を続けていた。\n\n"
            "閉館の音楽が流れたとき、私は本を閉じてゆっくり立ち上がった。外に出ると、夕焼けが空を赤く染めていて、明日もまたここへ来ようと思った。"
        ),
    },
    {
        "id": "sample-ar-traveler",
        "lang": "ar",
        "title": "المسافر والكتاب القديم",
        "author": "The Traveler & the Old Book · MSA",
        "level": "B1",
        "text": (
            "في صباحٍ هادئٍ، دخل مسافرٌ مكتبةً قديمةً في قلب المدينة. كانت الرفوفُ تمتلئ بالكتبِ النادرةِ والمخطوطاتِ التي كتبها العلماءُ قبل قرونٍ طويلة.\n\n"
            "فتح المسافرُ كتاباً صغيراً عن رحلاتِ ابن بطوطة، وبدأ يقرأُ بشغفٍ كبير. كلّما قرأَ صفحةً جديدةً، شعرَ كأنّه يسافرُ عبر الصحاري والبحارِ ليكتشفَ مدناً بعيدةً وثقافاتٍ مختلفة.\n\n"
            "لم ينسَ المسافرُ ذلك اليوم أبداً، لأنّ القراءةَ فتحت له باباً واسعاً إلى العالمِ وجعلته يحلمُ برحلاتٍ جديدةٍ."
        ),
    },
]
