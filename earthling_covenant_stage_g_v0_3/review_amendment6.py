"""Diagnostic for reviewers. This example does not set an acceptance rule."""
from fractions import Fraction as F
from test_v0241_ruling import settle


def main():
    a,b,c = [('root',k) for k in 'abc']
    solver,result = settle({'root':('root',)}, {a:F(1),b:F(0),c:F(1)},
                           {'root':{a:F(0),b:F(1),c:F(0)}},{'root':F(3)},unconfirmed={b,c})
    use = result.uses['root']
    displaced = sum(v for _,v in use.displaced)
    print('Withheld',use.kept_back)
    print('Verified displacement',displaced)
    print('Arithmetic sum',use.kept_back+displaced)
    print('Recorded solo debit',solver._solo_debit['root','L'])


if __name__=='__main__':
    main()
