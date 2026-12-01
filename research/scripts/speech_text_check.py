"""Conservative text check: punctuation/case and Russian integer readings only."""
import difflib,re
NUMBERS={}
def words(value,*forms):
 for form in forms:NUMBERS[form]=value
for value,forms in enumerate(('ноль нуль нуля','один одна одно одного первой первого','два две двух второго второй','три трех третьего третий','четыре четырех четвертого четвертый','пять пяти пятого пятый','шесть шести шестого шестой','семь семи седьмого седьмой','восемь восьми восьмого восьмой','девять девяти девятого девятый','десять десяти десятого десятый','одиннадцать одиннадцати одиннадцатого одиннадцатый','двенадцать двенадцати двенадцатого двенадцатый','тринадцать тринадцати тринадцатого тринадцатый','четырнадцать четырнадцати четырнадцатого четырнадцатый','пятнадцать пятнадцати пятнадцатого пятнадцатый','шестнадцать шестнадцати шестнадцатого шестнадцатый','семнадцать семнадцати семнадцатого семнадцатый','восемнадцать восемнадцати восемнадцатого восемнадцатый','девятнадцать девятнадцати девятнадцатого девятнадцатый')):
 words(value,*forms.split())
for value,forms in ((20,'двадцать двадцати двадцатого двадцатый'),(30,'тридцать тридцати тридцатого тридцатый'),(40,'сорок сорока'),(50,'пятьдесят пятидесяти'),(60,'шестьдесят шестидесяти'),(70,'семьдесят семидесяти'),(80,'восемьдесят восьмидесяти'),(90,'девяносто девяноста'),(100,'сто ста'),(200,'двести двухсот'),(300,'триста трехсот'),(400,'четыреста четырехсот'),(500,'пятьсот пятисот'),(600,'шестьсот шестисот'),(700,'семьсот семисот'),(800,'восемьсот восьмисот'),(900,'девятьсот девятисот')):
 words(value,*forms.split())
def integer_reading(tokens):
 try:values=[NUMBERS[t] for t in tokens]
 except KeyError:return None
 if not 1<=len(values)<=3:return None
 # A canonical hundreds/tens/units sequence, never an arbitrary sum.
 classes=[100 if v>=100 else 10 if v>=20 else 1 for v in values]
 if classes!=sorted(set(classes),reverse=True):return None
 if len(values)>1 and values[-1]==0:return None
 if len(values)>1 and values[-2]<100 and values[-1]>=10:return None
 return sum(values)
def equivalent(expected,spoken):
 tokenize=lambda text: re.findall(r'\d+|[^\W\d_]+|[+\-−%=]',text.casefold().replace('ё','е').replace('−','-'))
 left,right=tokenize(expected),tokenize(spoken)
 for kind,a,b,c,d in difflib.SequenceMatcher(None,left,right,autojunk=False).get_opcodes():
  if kind=='equal':continue
  if kind!='replace' or b-a!=1 or not left[a].isdigit():return False
  number=int(left[a])
  if len(left[a])>1 and left[a].startswith('0'):return False
  if number>999 or integer_reading(right[c:d])!=number:return False
 return True
