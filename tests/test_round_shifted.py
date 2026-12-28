"""Powers, indices and hidden words of a document: 10⁸ is not 108."""

import _isolation  # noqa: F401  # keeps the run away from the real cache key
import base64
import zipfile
import zlib
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from ai_translator.markup import shifted
from ai_translator.old_word import _look
from ai_translator.webpage import every_line

# One document with a hidden word, a power, an index, the number of a note in three pieces and a word that the editor has struck out,
# saved by LibreOffice: the DOC and the RTF whole, of the others the text alone.
DOC = (
    'c-rk+Uu;uV82`>~*R^AmQs%^gav60a6GuCk83M6vbCxl-;igl^pLA<C3R^qY;V|KWL{Ky%nfgFtOoT+AG-hgi@JW5((ZCBv-r&*17%&<$$X0*fx#zM{N4PD^!s7ikzn(w6=lj0%o$vhVz4yxHmDewR'
    'U2%hQu$>$<oAHn<t4@Hc%z}?dQ+2bMOvbFv*jQ4SQ7Mn16XRC|@|YK^arGcA0hfWL;BwFlt}sG?R)T(YZJA1KEFHW|DSXCArxz)Sbd=trd{B;v$(CoO&8)@itisk`xPEi}o^SrUL96qh_XVE+kI9%I'
    'dK_F0J^@yMYrwVOli*X}I;D3#(n^&NAbr|iLlzYR-gcB2G34@SGA4dBLZgMpZ*QW1G?h*bjOjh8(b%)isiVh-<H<1@6MMV3t~u2&BZ2d^D9GPy8|bfX-yC~zEDGZoQ84_7x)Mm~l@VzmiO{^2(Ktmc'
    'w_|-9rD2NFkcvS^fT95k1*j$<>I1auGlVX<D?nSQv4%QY9kdT@YF$mk5sxzscD6bx8F9MDz=N$t6vc0cBHNsMB9PZf!gq@_(JALkgyPT@qXhI1VqFc%StBT11x+`h=>*S!j#d|xxS%9R^=`rP4Y@(u'
    '?-uv(Zwt+?6VTNn=jgq<SkH>PN?ZYf8Q9TU3_ZorvzF$Rtfj5g=wmrsrOl1-Q4A};PTi1r0{Z~ZZXfw$WkM(iO`uMv%|0RgLPy?7ZP1&R*J@Y?4B26-gxpFImi9Hlx)EHFfc&Ji&kt!Qq<y8Z&o7<)'
    'oLiVaJ>V8qvWIm@c{SRNb}?xamsZJEh9<^t2iqYR9vQ*BWKDXFm5aYV^cpKzCZkDvUV*fuV2Z}^EnuA~g`xSBlewaEP71wLJ}ImOV>dcF3}e%9R6Ejfq`bj$@NxI+A;(IzcVQ@osShnVWVcjV)4mH~'
    'o={<)V2f8ixD5|sA1ob3J9C(H=#NWT0~Y$U$7RjB9<)u;J~}Sjy$-25y&>y#8O8}*v(2Kc7FZX@r%TF8bAPKAtG`|BSzqCrOpCKes}Vsg+~=^~UP5>r7V|8U>>Whq3l1(h<@9@d(m7A9foccoGUFs0'
    '53{`l7hY!03ZPqTmbWFRtepipbhP>QWx9Um(?6#>4*S0Nz)jCoe|wEBIH}Hu{Ck5sABNQ#u}z&5UsGqrm^v?xs80VjW1Rgo)thjZJ}dcr?B^Qo>d#j{sa@my=sfJ-H2qaG?;$yL`_(yBDEhK&<^9}|'
    'HA-fmHD#AjdG7PBk&##9qv=E{d2e5N`v}$727yO1z<>W-h`qW8%fwCp57~jHc26%gMN>o3WWzk>dz|I8vuv(x?xXkrpRz*wL#VtbE1!$A^82=03U6E37WkU7JbLccj3}*8sfj4cG40_!8!k}BC5%O1'
    'R@*ks_*eC)ph`3T(b-rSgmdC=v7pg4+xa$Z{I9WW{QRMx-n)Ee{9JtS^qW1srI`>801cEr_<cNmvNRK+I_e-TxSWpd@1+nOptFa5{g}(Yv|k+Z433<8r=3gR9o>1_rcIkRZQ9J2S};iyy}XmySXAH-'
    'xeN4y<=|?t5)6Qwz*;Z})`2^~F!;WgXu@mUX{Q;wL(_EU?>qDdayA|zEGM_<j|hq#CijhZU6C45?-t~U)M%h^>_9=@kf{Nm2P5j9&rG(Ed&YD+yYP?g;Ux!=L+5td5u|V@QDdh@>!z-3)~BxTTt9W8'
    's1n>Td7&r(*5UWiWQ>A*CzrOMw6Tu7LED{69}D^Z4+m84I|TE!;oHQgJZ3;P$%ktr_?Ov7NAkAcPnx{n?j-dD*dmVHoe&)~MDc?CR|4&<*O7;Qw%5E<9incEqUVL$;8ptbdH;uPtu8k5Mbt&d;eUR-'
    '$z#vY+XwExF){b#{(jg9{pLGER`u)Pmnz>Qb;YO|X}`22F5}QDDhlX7KZ7uzTNM3AbAJA4C_w*)to|<q9_Ib8e*s20#oG'
)
RTF = (
    'c-rk+ZExE)5dNNDp$`QL6lh9PuSPz#1BMI;T5N6i$|0a6%3?!PDoMvN0{{0NC0TK7IZ3x+SPKS7e0=VB_uLCb1@JA^w!)MtBWTI1Dx?fPBvW&YNPKcjt43LyOArvPbhBWJR;~U_XjRlq8*WkXK`gil'
    '-ttxOlhdDVz!*;(li>Y&kvFol0obgBF$WG`Yr%Sx@L0?Xk#o(gXjJf?Yf;_O7qnv1?vvScZlb5Sff|fnItKmT_!!GCqma-_33=e;7p{I>GWDAXe&;GU=b|%Cr;WeYoI9Fln+<fPXk??IHD^@w645y*'
    '6{5LZa&!ohINk+e`4HSYaH|Oyd+?s^5f?`S_AW5Vc0pJ^1oxiZYQn`Hyk~pF#eP6MBZC5jPB9~AuH?q9B{wza7Gy+?;x`t-36e!k8FY<RhD4P0$0x%9l~#kQUx#5QRGgrg&{}kR0Bb<_EU9W%qAaXz'
    'nWpu+t>F_Q<nYUo^W*Ts9YQ!0F3RZiifbj*9MLlGTqZkVg13!cxU=NQV{pd|FB^s9o;yzNlaI1H@|5LI;2%H6pF}PLOc3zot-6<qJ6aHObe~VAaL!o?`2~2$A|BH~(^-)0i&_x<lN2J_#T(r}kibAc'
    'd6fR&njj-d3a;g1DJ_0vo^bT=L`@~}rYYCK2cSEok=_kcGUSnd4S8G$vrQp8=tOor1Iom|ah%;0^|PcJDHMN@znIM6JJz~OXGmgpki_i2cpyE2{S@~fRLO6E`NmzAnqR~972JMQR}jm+H?aO@dqL-1'
    'xx2N|?v~a3T~&#Kzar5oIZaQ=vkRe?H<!O=$z>AlT3oie`NRwRDkA9Fo28KDO9G*Usv5X2HHX`JLD!JRqJhWd8qwOxLLo46Y>sPNE!0tUm(9{}4dGkkjGI=m1rJ`g?ay2r=+>qK?YiY5a`y-@DXy6e'
    'aD0m3XR~o{UzX)5nw@mjW=q>(dM)_M6ijlApu+GhH#NMULG^QewbCt=kG8Dky2fz^hoO^Kn7Aj_g6X-$(IDwjvZIuDl7V`a&{yaIG}Kg9Dd?zSPSCRG^h*UpaRnD6ZRaa<qxuN#ymoRIxr^pjW5C^o'
    '-Cg9{1w_a{xxY{j4Tl{hZEOKAoOEEpxGKx0plnCQ?lz1ZYrBAYnYNo9r{^s#>Ry1#&td8cD2^^^E16J%yS)F$xAtuZp3r58qBN$@!-_6R6s5Qq!<Zx;3Uk--xE}2z_ny@oB?ND`CQ&jQP!vMp`>n$s'
    '5{6mWYm=D33(s>>431AQ+J-Pon5-VmcJ@X%oo$1lXv+_0@$87l^E-!mkC3hE-JM^UuUSv?#I-H>8hb~=<bIcSO8CcpY^VgDu>5nk*ioDe6`m!18^4iKA)JxzRC38JFWuu9j&u!6?Bvqg1;{VK6h<nJ'
    'vMd;Prx_ZDFig|?;|=EkWrG&M|Fqvw)zUZ}4lW$wco046QIC4mqaO9BM?LCMk9yRj9`&e4J?c@9deoyH^{7WZ>QRq+)T18ts7F2O(f#kp9DXfH?S6kO3X|z?)olI(;$7iT'
)
ODT = (
    'c-rk*NpIvt6u$E-T1Iels+VLYZ91L{iUuhWf&{UNL&Yw;OJi4=s_G>-KnQ^t2~HD)h64x00Wl(sA~Y=XXP7LU_zS%9)^?}ub|#Uyv=mk1s_(t`)!V8{8QhtML2FEeq?~OTowc^nBFy0~W&W1&*8aA+'
    'Y22}27;w*{4zXPBj6%Yc>2RjtcMGJMv>YjWYRecZ6<G*PCX=;EZ;cBd?Z1iinyJWCAtOcm!gYg1=x)2+Lq2k`!seKg$%~o9bg06G5}kg(kK)xFDrtr44ti&IXU`du5Sx@qg_%QUQtoo89PDus$_jiJ'
    'CCeGu<zb~}K$v6<Zp_ir5i|l%js&wfmQ-2{heTS+v3NvS=6<V)w&I{AGum`hX^kz)hFA?Ne7uQvVKE+dcQSmE5>2h82~@DhInT{$fdr9xXB{Qqvz;}yG?jtramdgx!ipXQ^F}ANRwsfgBJxlNl-;XN'
    'JiVF+THs0TmO5>uF$E@0EfWU^POf|gjYcAfL9T;HK=j5X>a2D0^3rlpZmGM3pBJsiM+|BU3O)57nMOoVy@Z2U%qnRp`c10CpmD5Ya8X*#_$(DxbC$W+JjFn+o7=<?`uZH}qZm|-U{hNf3oWup)D=Cq'
    'xp>bl%8E$U@Z3OxL|mw1l}}SsIe1Y_IoB<QyB;(=$Z8%{l)fDMjbl6ZD@w~5V$nFtF}NINy@_S<D))pqdX4i6&+!e3!cB!WwkR9$=cuqWP6Z7`m24Cq5Yae+;EcRfW*#Mh+bl1*8Or&j(9(&zRI+d_'
    '=oxl)2S`pGiSh{#?gFNV9b&q~38Xzph~?9*<XiLDGPVUFdzitA2bq*%LK+;FmWm4WqUjR`^q~vNL#aquf<#m~aB_{Ypm8~)dImcb{2T|VRYBxs9C7)|94?ux<tBKD*-cRcm0lxm8u)*Z>)a$eIiXTs'
    'huzzRy)nY<UD|q&u-08dE7@H_Hlf!j>rhoer1N;BAP9;&W~?W#lz1%dX1|l$O1bM}(Z~e!hZ#ZX5}_!Ot@zAzsf+>)P{vt8r=Y#YRQF1zinCl&754`@g5}o6=1W&F+q+4#EsrN&pAhN~p)()wz%7L<'
    'SumloVwNs9=em9qTn`pI2vsIWx^TeV!~8>QwFhy$mB7wD;+k-jGCxa#cru&XGCUkeVx$7etZNG5>(Yd-Z&5fd9MxaH-S5Fq@Aj>YKBPm8UbvKMa^d2sx0TaMRKtPdaeLr8mLmvOT-bPk3SW8!4lZJM'
    '+ud7cy8}P*dOVjqqNFP}7bT2hznDo#_Tc&EV&NM0*{|Q9J^W&T5~Q8}F=L1p>^+;Eb75*uk`G7l2F|PZ@?@#tOg>WZ5Flm%Z#j6Swo?ZtL|+SnkyJ@H)WN@&vi+>nTu+Nm-s>uPHMsy^ThBK2M<Qug'
    ')y}U?fb)l6o<2Rg`0?YENQBvCI5brI;^?c3li$w1`{DfCPcv%(woiXP`uETKop!A}<o;$!=*i==2T#tAAA{)KTFG_8?iM9q|NEm)X6d?of2YUC%b2}i)L#pRdt9e67&L!S+Vj)T|M}^gE7E`V$Ae<~'
    'X%+r97xoxrU!45%?Dx;EXy@$F$;H=yt;W^38du|LT#c)7HLk{+8ufK-$z_q1E{l)umu_&V^nyjD$1SS(_oDqDb8rny'
)
DOCX = (
    'c-rk(O;5rw82&4yckJLm$ig6Aj5j^tMdM*?6_#x6(iWySHO6Qp(GwVh2M@-Bk%)#E{Q5J(m?!^&9ezdP2MFGpG|#(!ywCfzeY3nxWtJT~QbLqj1ZyBRp@0a&1~Dz1*T7tMDw+hDbjnjrViX;Oc|@$o'
    'O!YKS;M`RqWJUowI-4La!eVZTP)FyYOY_hp)O0B^5MzSQv0+?M6422t3_{8rF;_zChCq8TD-3+Kp4tnhGFLZ{23(35q9p{<-P%s)z8ajYg-iL1!)FRlE$P@|1vmg(P~8ohSN`E~_h92&!e3cBXVs_M'
    'a!mP25~6(4w(>X<%Cj}Vimo_!gIX>JgD6doAg^`lS6bc1r4TtioW|S`3gdrQIP<W&{>dA@CdRPY(P=dP^AZ+DAQve=NQl^f>R%ioiSD-^Pxr@lPwksZpA-|>Vpo<aenUWf=tW*2R0De0F?BAy<4Qac'
    'RbrxL6-Di}dGH=r_-D~FPx}`~er-FXeH;0ZDn^FX88pw^*PG+owO?-rdv_8gN|Y#3qC|-j$A$fM+L)_nJVNzcFMnM`!nc<&{CH)jp8>AEJ3I'
)


def packed(text):
    return zlib.decompress(base64.b85decode(text))


class ShiftedTests(TestCase):
    def test_every_format(self):
        with TemporaryDirectory() as folder:
            for suffix, content, inner in ((".doc", DOC, ""), (".rtf", RTF, ""), (".odt", ODT, "content.xml"), (".docx", DOCX, "word/document.xml")):
                path = Path(folder, f"a{suffix}")
                path.write_bytes(packed(content))
                if inner:
                    with zipfile.ZipFile(path, "w") as archive:
                        archive.writestr(inner, packed(content))
                with self.subTest(suffix):
                    lines = every_line(path)
                    self.assertEqual(lines[:3], ["看得见字，10⁸平方米，H₂O。", "山很高。", "他走了。"])
                    self.assertEqual(lines[3], "段落" * 400 + "。n完。")

    def test_what_is_a_power(self):
        for before, text, lowered, shown in (("10", "8", False, "⁸"), ("x", "n", False, "ⁿ"), ("30米", "2", False, "²"), ("10", "-3", False, "⁻³"), ("H", "2", True, "₂"),
                                              ("20 м", "2", False, "²"), ("дом", "2", False, ""), ("雪", "2", False, ""), ("雪", "2", True, "2"), ("第1", "回", False, "回")):
            with self.subTest(before + text):
                self.assertEqual(shifted(before, text, lowered=lowered), shown)

    def test_damaged_changes_of_the_look(self):
        for changes in (b"", b"\x48", b"\x48\x2a", b"\x45\x48\x06", b"\xff\xff\xff\xff", b"\x3c\x08\x00"):
            self.assertEqual(_look(changes), 0)
        self.assertEqual([_look(b"\x48\x2a\x01"), _look(b"\x45\x48\xfa\xff"), _look(b"\x35\x08\x01\x3c\x08\x01")], [2, 3, 1])
