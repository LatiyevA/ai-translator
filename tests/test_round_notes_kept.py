"""The notes of a document follow their paragraph, and a reading over a character is no part of the text."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import base64
import zipfile
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.markup import note_lines, read_with
from ai_translator.webpage import every_line

# One document saved by LibreOffice in four formats: a footnote, a reading over 林, an endnote.
DOC = (
    'c-rlnZERCj7{{N}w{=@Lx;GeOxH9S(WsHrDxgp}-7^ArN;Y7xu+q$h|YjH0Dgb#$E@&S{H34AdU4H~0_OicV>j1m+1pdlI~81xG!M3HC&VvKxX^?%MiZST4@Ys-)j`z*iSd(XZ1dCooOInR09x8I~('
    'd+WojpD9S5BrQ#O<H?{(V<5$MVJ6bZv?;IG>r3{=<dKql^2qB@hx*e4UgvSZ2;xBkNCYO31d_o5#RWv&r^;hY9zAI#5B|o;LYv5q;|Lv~NMs>AMy)TLcc#L8E?kM(kKVp7en;E>d4Is$e;P;!8Nw%s'
    '7J*E#7-WGZAR8<NkAWOu0n0!xSPrb<agYaAfPAnL*uW}KAoE&?;~IHhjN@8R0!qO;PzIg=<)8wr7yTL02JjTv2%ZL&pbAuj8c+*1fjY1m)PpU+4z_}4Km%w5O`sXHfL723+QByPEa(8wf$iXVumg00'
    'ouCWs0=t0&bb}ty3!I=2^n(HUje`#`zA|XmCMZ5+h}Q_8xS+U39k0IzSI>xN)YCU+>F|v7uCDd$86S4K$AnKbwDGiBPmk~feqM+Ralf#f{;D|t!rZ>dlwm~Fk_yjCfR-J?BNajUns0kGqMQw=Ef1pF'
    'FiLtz`f;(9Y*tof<z7>5qb9qST0o6GlZNZ#b)#Twy@s0YI&#<RjANk7t|tfX@2aoR!9SR}inX#j(LU-?XAabz3-PlbK3yzY0;7aHN~~j4nMY}7Zc+M~{b)Beb}OwjG6xQwMi%<3Y&4Z~$9r3Nz5)I<'
    '4j*yB&Zua8HFgtiv>`txDz(Ae`Lm3biB?!A<GEY>I+33m_>lu8;DC?ulo6qYw~jpX9d8ON7o|A!y;l78iRYb2?Gc`-rFt7fJL49Yu~P9S?>BnGuvbPl*ee$KOquakXlr$_#z-mcxS-PJ@hIJ2z6L8p'
    '%xSV4P@M*pQnsi<rRuVg>uNLCQz~k$8kT#}*ICeNowOgh;PEVjQhU=GgGSWhnd2fxtueQ-ZpLGk4iUhGui?*X5aqb;I7E?L=pA8|B7Zf=-CjK5f_}Hi-y&$+FY;$X{!)dTl^Gd-m3!1qBg+$Cc!cGN'
    '_`5}v49^q4$`o%Yma1tfES+H0LhsBP3w%iu;_mLFXQ#T3wln^|5mwV-E*-gD1s!jT+?r<8f?7jX2o1bP7?V9mpikH~E!Ed^kWAGnorZ`q{N^u4rKjQNH;hV;lO&@kkC17_8HbtB#qll({*&o}1`~)O'
    '2t{2-5nDmVMLmDc5PSMzJk4eur36yPe5%Z<gl5He#Lwo16D*uApdF2ESOiB4g1wXWiE!c(A)hzFb<h(|AJc|#FpNO!5gkQIUU=545VBmdb8+z;r_B8h4<p?o*g5>6!UFqFp{p;9Z`x`IFLxaxoVK6?'
    ';qPsSRtttBPGOISQWqa0g{iAf1ZOAm$#wCd-p0$w9R2tD^r*|Q!aBiNRJqATm|@0OF>3h|)jhyw8EU8ooEi~;baZ$^KO<Ey-&mm)V^k5pVsamYw4(Xf8PuXJVOCPaIXOJnT#7rEX0~xHU3=;Dox4o~'
    '<_}&o(yA37UFEh9$@vwN^OJZv4@r>oi$pnZFv<A<?-lpT&;9M5GI!F*@2FJS3+H?``TZTn8Z7ZByIZNBtBXkX%ouGtJVOq5`78w&uUklKk^|Q}WqzkUGpz?$Aet7F=LXezupAS=BU<twIlPn(X_e9m'
    'mN&J^3^ZIhFZFyDr0)l0u@pu8m6pPZZ6W1jeRS_7qSU)p4)ujznN>e%IVQ{ZM2PZzROLsl(rQlXl@*DHE$8%djHB|Chf&@dx*F@5ViJ@8wG<qr#%nKH=;p~Jy3*+Ef4NaZCU4@t%6(~KPoM?Aon*uB'
    'AoWm*|0-9kKkyxc^>a>Va{X@&U@S9A#k5wWcmN;t=i@jE#&MUgpA{ixNUZRzqyjqCzY_i5&666^6eZ!<*^E5mOoOq->9$v#N4EFwF?r*9EW2`=c)D_@;NbB_TjPx(B_%0V(V+xgQ7T9WSs)v{3*H0o'
    'gR|fh@G1BnT#>6c^bh@wzdz}EtQ+}nB}2>i18AF(71>k$i`VK@vp+RSm6}Fc9Mvf)e7KIfG=WK3&)>;<zAo#T&jJ2WoBuWB#ZT&sX-;uTeercj1u>a6eN4<Et(6>B^*Suyv=H|e&w39tDkYgem*U@p'
    '@I9(5)%ljo`7_4Vw4sP9n~AEMHIy@Xq|h>Xv1-|*TbB!#Pq=kfP=fpUYbm)X{P{0W(OkZC`HjLQ=GRYQ{#$VO9N%Bl2c_{nu}liA7@Adc-B9T<nLnA&{eNCh!F!0ay~8K<7qWbgUL%$@_fiwa5QC8~'
    'Ex{`^a)r(t!M^&Szo9i@tl^Bh{1RZD+to&3pXb-NQc+Cp7z1@jorh#;Ka%}_p4Z_7<y?<(+BnL8SnSyy5W7!({vFf6K2|8nmrJIG2)=(cI4jRPgsonx#j!`^#3}qRT*->!`*|4ity}45SdOeb%A>H)'
    '7v0C^u?^qP|9|`oB2#<G'
)
RTF = (
    'c-rk)+m72d5PjdTAc6q7ph-yTV!L^2f&?wFNRbQB3kU?1M6J0?Qwm9~cVXz?J0vArw%6M>Xn_{Ui*-00o*52jsF63!xSBAotz?y`>x6N5D6TIErrFts)s1$pPyjHiO|#;f)vftLSzRu<vBF{WNv?!N'
    '@5CB?@bfQwP$qXPQ}pq6RWvH-fY`33wMT?M7|Ekba?0kpEQH}sHX3~tM%Ekll+|3hLudLxlb*6PrGXf1S%L>~ZN_RX)zQjdgnr*~{hLI;3ypphGAQR$LwKuB=p4N@LU<cNZ+187PN#>^myK!+#Qr5S'
    'qQdL~CN*Y->I6O((JY$^VR)Z768O;_6bIr1-4hfi3`Ppr|5OOW`^1sikM5v25FhBCpg1&07Ic^Z5GEG%r4PAvw@TQh5DqYAR*M^lp+r=<WE@V7*OsP?$NHEP#FR5I6~{>uKrJZFC|k;~24oEY-K=F*'
    'I@NN+mbdK^p4cz;<I<NFWV)x`GF=IyC16$+fhU`Aqj!y2`3mtK6J`r;Mb&6JI84dD$4Sn3F}gaql}5Lux>lGqol{Z^C9VaGY(Z1_<plVyglKiFA7ClA&OpNR3fw~^IPsK~mSoX7JV)!6&~1dgH7{VD'
    '(v24IC^6$@=?CaTS4d%ZRQW)aqqj}tbmIhi4K>0`C(J}`HmJ=az3p0Ib}K%JS{R{Av0E@77R=EbU7e&|3|fmR?YLl{)%utZ;Xe_5DE&J_e<I9~sfR%xERj1bMJ7dO5HYptl=Dh~HO1&vQ{AFZpg0iF'
    'U8azMfo^@x_fF~*<+-#YTXN)1vLhP{Meef}ezS4Qy74I&lU}0Ny!DsxK%E{@rziZ3Ea)d)iJM_@cC>hskQDDHq<ogZAt)JtwSVj!!@FFXL@__&&%c^~Osavt_X(&V#EutAYyym9v1%1}LRRD~ibJik'
    '@T=?6U%mlfLQw@^9XF1{*@aQvDAla#CXO6fL+la8{#6tyx>XTM06g}N;{KbNZ)U!k`TJ&q5h&A8%pNz_!WdbJNlA~QQFl*RHl2o+Ls`;?>)=9Y-=Q|f_o_zxT-UM`FKGIlKA%0O56`9UZa)7y&p+qs'
    'RO54NnoCi-7b(RLUv*Md&nWOoT{qBJ8Ua1;irqpFvT87^ZZTVWEHwrtBd+h6ZH?3?r-RF#6$Z?=w)dYDu<;pQoQ1B3cdjAqT8gzTxe^3J;{&aXUBX8PT#SXeTALO+Ue<DW=PpS;Pv#M?30dHrt+=^R'
    'gd}M|W{cbw6#-e;dIcBtRp>Qr?X-qQ%W@BlD#LuI;f}t7W{|ZPYkQ-kh4y0Uaj+b$g_+Udbl|3gVjO^l;?n<yOd=i`>q_{FVuKf4=&EW;#wSyJw_x-!bR%9YT2?M2=)paB)s+wvQ!#iYNR504_;0s+'
    'o8c{V<Mu4W(e^%5(U|`J9f#Q$wLhL(h%N6XFrTq5Az4D%qoigXSuFB-gb7Kr+(QI-o<mdt_h;TVitHy}t3ylumz4H`_}}aD{U#2=MKPHV;i7q(F9wL=TRntmvl+V8umHup33)U&GEua@^{;P`M#r2_'
    'xQ;@HI2&Bb77H>!x*+KQXX#>aKhLO#wDh`3HtMEHHtrAm%Q<ESP~eyXeYjVLXiPW~oX!UA1VT5D(TIxhxh;jNLKqbE)7GI4dh;GJ_7q)~Nq9bZ3sw02;hzc*!rZbA-!ZIVkP?p>vy62uBKR?c;mLRY'
    'Br+0C;)%chz=W|1O!R%fb9I-+e|ki|=KWs~cb-)K&z#hx?0oXfM+kU4srek=AN`3u7Uuu2oVKUp_nyt@K{*}ovHt_{=Ht-'
)
ODT = (
    'c-pO4O>f&a7{2dU7#gsfA}ij2#!J-87IZ*zSd(ENmx7iknJ7hSB;}7=*28*Ouw!>vyY{dRL)V>lDZ2cdB@TAlU)W1glIaiGLcNP)zI@*Ic|S=yhj%9_?ToOHgtH^Z-|IRZ%t9U!mK-^sogce*oV&q0'
    'hdho+i2D%_^At1XhMXz*+W~DR`=OLQb>s|{%KDx+9*_6Ny*(}x@BF@}_gsZ1%5zF|BBF?{L+^LHJumShq>wuzc>HdqF&V0Kt%iSaaNrfYHB^!Y)4un`>B(6*#3^zKlM1mA&$XiMS~WQ4B9#sJea~!H'
    ';E1P<mI2}75u~w3%TSOEGMNk3=SULSXDG$8ufjghFsstvx6%EgXhx!`+iGj9t(zh>Y{>B)?-VwRkJFP1Z(5=)TiHMsALqQL(+UPrW#@g*tml!nWtvFp#vD2{&5$Akx=cFW$T}88VNsWw685mU@$_z8'
    'Xo1EXL-M<x##o+&8$AgT4Qu0bXqF3FfTGaD6zjmH=kNLTcxgQtw=!KKsfRY^IfL1PK`--%Cm9w*Zy{Q!^%pGId6Q~NTi3b(+uCaG&sJr%#LVONEe3k~H7A17Z|<=JuK?K<Y|Evwa75aUMxqzBSMNo('
    'uE^8|KR@sU&bUzalut^k8oaKioa-ZoM=>0D(A7L^7=1ZPTGw`zG>ld_M51+-3-Dr@br9R?wRk2J)oa~XXvyCcE7Vq5V{Ki^-(tebI$0KMlPpgMShQ{+xFc7_EGC#n?fQbdsa$Rft!>Pen%1+R=LFRo'
    'z}!00s|7K<1>6{g*o|;VWpHR5tHm9&)_xp0#{%Os#Nft*PO2~|q0@ye+koD56U@MUI0faHNa=X(Nc^{EnM#Gz1xQ9z2>0U%2~r#yTU<CHP|czhIt}5zhcYfdT*4V)iwyivu7Sz8m2Vo@!a2cH#CCD+'
    'bId-?5&M#KzQU|?50ggkR*-FS*Q%~wQ)8EMlq(2Rk<cyd)E!@ZE<|%b_iM7!d65sMPNkt2ZU!@mg(6sXEGeQSfzhKlR*o%)7>O#T5)JqW&O&pNtliVGSgy?@TaBRH81QIXFZ5O1DemK3VpsAQvV{`t'
    '4g^LI;Q_2fjv<r+A@SEa{BWpKwJJ20A|f-2rY_GFyq>U2;Q<U!dpLB8ZIiZ7D9xoZt*3+7$=G>S*4?bY*PV@gWL^zB+c_plE=+lwlRq>XMS)$TcMl`|!|uU;_kmv;T;lPa;P%z4>(>{zzrX1G^W)2s'
    'U|8DBR&Aca52*-=$O*3hdNO<V%k`UY4VH0*4V=KG6f0Iy>J2xfNJ0z6oGZPq+Q{q?Rg^yPOZr8rg*5Hj<l1p<{O0@TvnP*letk6i<L7^`E@zjIZ?0ZkUp@c(;!#PF1vZzlI~N3?bo=zX+h-SsOi$Y?'
    'pPu$$4sZuZ;$ZgE52c~G%);nz0aU=o6f#Q?=t8W|>HeCW!egO1rDV61eq7nsUGnDg`t{4%pTD)v;sS7cLqXU#-#mqeS|qSer}?VnYWP1z@E^(eKP~'
)
DOCX = (
    'c-qZY&2G~`5We#imhY+Kv{c1vQk9kf5>!zW9$;;+?FH|ywYzDWo(cypaE1dd;=%>`00?*+N+V9Z0<->2oF)qN!X+Ee&o|$Ep4nu3=a|OE5f+kg);8_6rfFd2ai6fTZ9W-v8(XF!6=FV$Im2ypjHS8L'
    'xwSoVeC`b?X378rCLP{3hk`lMi!ep9L5U~0<bi5<oH{%Rh==pT%rivWjFd_o%gU41c!C-D0xl?0@F+qnOWDtBS*>Ps(-JsF3i!&1B(gv|T2}vv#zov{m8v5y{6ugMO9?{IIIBw$VI_>+T%lo&Q)VQq'
    'RQ3fLO_iJ_vY$CCL^%gp(pUo;xq2xI;MvU@UOz$!uF%4pq1_jJm=tK#Tculy#Is?d6-(fax+ErQoHkyOvNvwVs;=3;;Z4ntef#eKS|tGWoQEOf0=Y445->4zdj=qy9at!r`(u43=|@kbM_-L&Y>b>E'
    '6t~R>80p2dO)HHjJ}ErS%p?=!K>%1?3_3%V)&^|!$U%X^uy1xN4<yV7YlK*sE_xaRYc5m?_0%h{Q+s9<nw3?ZIZH9;8#$^oxwyFeayt3^!T9y=llG|0pJguZ^gs_uys*!kle_%(=IZ?8<=2-p#HOR+'
    'n4#3=TrsZjAr7#BI}+=v6=YC%Lmu(r1r%Y6x%~eAdUEz^a(+6`Wj1l>j*GKbT6SX+vVvrcgItX$k%iH2m8L^PWZ6;6F70=b!~=Y+>aLjhh3O<}>>U)%R1DOdYF*Bhu8pKeNZWiwTrAT2+UR3J0zGQc'
    'E|b@}vLQaH6PG7@wPvQ}iwUbwSI!Dp>c$o;fA#+DBF(Moe5(+D`HQU2`Lc1k$NVMJglpc_hv~=Zi~nucK$f4+&tTUUag*3nvs;usu_5i!awdK3k({VikIePDE-mIGEDkwEEYF;YRpX=-g24jxP>8b@'
    'ld!J`5&kdO_8t9;1Y--|H@DWeih##RfK~6D4qD&PF@l8A)MGeQ>CKzouo2wf<%8l$6{fo>JuX*@)7+VtIvCPHMm3;nMhl%RXixC6;{e4nZ$d#!`$T}gddUh!#K6t9D3rH~pC7CGW7qiu(Qkoj'
)
FOOTNOTES = (
    'c-pO$&u`N(6vyxU6_M|4k}?pAn(V+dgoF^H;}38hr!mAoWIN5u3GK4W#F6VbAa48z{coVX@-Oh>Bu&_=sbgGX+5W!I`@ZMc)8lhqcuT4clOjgpI6xj1M5atEV)X9pbo2~)#$u7;LJAtA6*cHMc{Ht}'
    'OiC-HrN#q<Fp-Q=sYPT+PB}Is&WM&qW_Cm*k7SlHLfZkg5jsY>wJP%cHfSsr6|k2{&9Q~4UieMOi6kYb!updSc<O6fU<-y#&XnnB%e(R~dC}>rL$X#<r%Fpgje$<^qRGoK6FW>898hr0*+r;BGN&3>'
    'gOq<8IcYX~qPd0K*%*V3wtJ2OyfC=Io8?&1p0;=x?S+=5>S&xCQZ2{&L#gVHDLBzNE0|rm!h2KU(ZgKb?AgEZ2LDg^<bHt34!}wDav`L~^8&6CIPvQ8JRqWEaHG5`Vrh)vDprwQDUcefu*Ozur&I3p'
    'M%ROG2J;cLOI*Meo*+M&`t6S23!SXvw30^PzFqP?M#A0*k-{=jy4yGVPp0-V?`3du%YmBNRYAM-r>*>qp4-|8SSyv%@PE8wg1#>K93DWoK4&TGqJl=sL<%c877O<#K0b2i0&k+W&CIFZlP=8dG>cue'
    '`>Jkxr1u(qo<kRi1y{qq^>x3c*{(rDUaz!x?kw13^Z9!F<#O}=V*BIU@AcL8>T<LG`fGjt^V3DGw|6vpFfqv=HWW28'
)
ENDNOTES = (
    'c-p0u%Wl*#6o&UaMdbaAlc69KP0|GggoIGVlm~DeCo#kq9XpfG4zcDz5bBOi#p_VPYv4Gyp%*lzn>ap~@BHT^_WJl-)WMd4;YubbT81cKlB%4`GC}XpUM`-Yz*r)4QY*<4v||Pxr;pZc%w#T=WhQV0'
    'X=0V224rk##RM@6!6_)C3cH|6#HuJbWy6Ao3`kIAt&TAsl9oy{>3oF(L9E+CiTjijMH|7S#j7xUih<R{I=!ai+KjaAzv^#AJ;t?%RBaXH8Wd&5xIu`zuPX?b6DA4|Xt?7{8TydQIgoa*<ljP0dgn|u'
    'H;|KzrIRsC&r=*P3a{}t713;_l@Fu60@dh|Cg>sE3IZP+-AzopFPib1+nsNG78M;mOx5+7{U2}d|B0U553rg5g2t~)seoj)J4sGS(6tvhB1-226|^zW6XXtJ8{3_Bk%nmk#47M%x_dzPnCv)RV{gOW'
    'jVIPkY&2u3l9tQHAEnJ5C2ozmN4eF^)2E)OH+ENd?k%Yk^rDYGW9JrO-&3PCxG(pHOZK)AnY)?1J>xkalfpif%iLKiB1?Z+JwEaybC(s^e&?e;&@s(>dLx|n>c@4^29wV%x9NOdxd~9~L?Ju_rl#Mq'
    'Vw%l9Z4R^~^8#%8`{Ls2$Cs<iZ@<2O{rTy07h~_9>-=ugKgCZ8Wd'
)
STORY = ["第一章 雪", "他来了，看着林雪。", "（注：原文如此，指张伟。）", "（注：第二个注。）", "雪停了。"]


def data(text: str) -> bytes:
    return zlib.decompress(base64.b85decode(text))


class NotesTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory()))

    def file(self, name: str, content: bytes | dict[str, bytes]) -> Path:
        path = self.folder / name
        if isinstance(content, bytes):
            path.write_bytes(content)
        else:
            with zipfile.ZipFile(path, "w") as archive:
                for inside, text in content.items():
                    archive.writestr(inside, text)
        return path

    def test_every_format_keeps_them(self):
        docx = {"word/document.xml": data(DOCX), "word/footnotes.xml": data(FOOTNOTES), "word/endnotes.xml": data(ENDNOTES)}
        for name, content in (("a.doc", data(DOC)), ("a.rtf", data(RTF)), ("a.odt", {"content.xml": data(ODT)}), ("a.docx", docx)):
            with self.subTest(name):
                self.assertEqual(STORY, every_line(self.file(name, content)))
        self.assertEqual([STORY[0], STORY[1], STORY[4]], every_line(self.file("b.docx", {"word/document.xml": data(DOCX)})))

    def test_a_broken_list_of_notes_leaves_the_story(self):
        whole = bytearray(data(DOC))
        self.assertIn(STORY[0], every_line(self.file("a.doc", bytes(whole))))
        start = whole.index(b"\xec\xa5")
        whole[start + 0xAA:start + 0xB2] = b"\xff\xff\xff\x7f\x40\0\0\0"
        self.assertEqual([STORY[0], STORY[1], STORY[4]], every_line(self.file("b.doc", bytes(whole))))

    def test_russian_notes_and_other_fields(self):
        self.assertEqual("(Примечание: слово)\n", note_lines(["слово", ""]))
        self.assertEqual("（注：原文如此。）\n", note_lines(["注：原文如此。"]))
        self.assertEqual("林", read_with(r' EQ \* jc2 \* "Font:SimSun" \* hps10 \o\ad(\s\up 9(lín),林)'))
        for code in ("HYPERLINK http://a.b", "EQ \\f(1,2)", "PAGE"):
            self.assertEqual("", read_with(code))
