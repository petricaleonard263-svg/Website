import hashlib,hmac
try:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM as NativeAESGCM
except ImportError:
    NativeAESGCM=None

def mul(a,b):
    v=0
    while b:
        if b&1: v^=a
        a=((a<<1)^ (0x11b if a&128 else 0))&255
        b>>=1
    return v

def sb(x):
    y=1
    if x:
        for _ in range(254): y=mul(y,x)
    else: y=0
    return y^((y<<1)|(y>>7))&255^((y<<2)|(y>>6))&255^((y<<3)|(y>>5))&255^((y<<4)|(y>>4))&255^99
S=bytes(sb(x) for x in range(256))
M2=bytes(mul(x,2) for x in range(256))
M3=bytes(mul(x,3) for x in range(256))
class AES:
    def __init__(self,k):
        w=[list(k[i:i+4]) for i in range(0,32,4)]; r=1
        for i in range(8,60):
            t=w[-1][:]
            if i%8==0:
                t=[S[x] for x in t[1:]+t[:1]]; t[0]^=r; r=mul(r,2)
            elif i%8==4: t=[S[x] for x in t]
            w.append([a^b for a,b in zip(w[i-8],t)])
        self.r=[sum(w[i:i+4],[]) for i in range(0,60,4)]
    def block(self,b):
        a=[x^y for x,y in zip(b,self.r[0])]
        for n in range(1,15):
            a=[S[a[4*((c+r)%4)+r]] for c in range(4) for r in range(4)]
            if n!=14:
                for i in range(0,16,4):
                    x,y,z,w=a[i:i+4]; a[i:i+4]=[M2[x]^M3[y]^z^w,x^M2[y]^M3[z]^w,x^y^M2[z]^M3[w],M3[x]^y^z^M2[w]]
            a=[x^y for x,y in zip(a,self.r[n])]
        return bytes(a)

def gf(x,y):
    z=0
    for i in range(128):
        if x & (1<<(127-i)): z^=y
        y=(y>>1)^(0xe1000000000000000000000000000000 if y&1 else 0)
    return z
class AESGCM:
    def __init__(self,k): self.a=AES(k)
    def stream(self,n,d):
        out=bytearray()
        for i in range(0,len(d),16):
            b=self.a.block(n+(i//16+2).to_bytes(4,'big')); out.extend(x^y for x,y in zip(d[i:i+16],b))
        return bytes(out)
    def tag(self,n,d,h):
        k=int.from_bytes(self.a.block(bytes(16)),'big'); x=0
        tables=[]
        for j in range(16):
            basis=[gf(1<<(8*(15-j)+b),k) for b in range(8)]
            t=[0]*256
            for v in range(1,256):
                low=v&-v; t[v]=t[v^low]^basis[low.bit_length()-1]
            tables.append(t)
        def fast(v):
            result=0
            for t,b in zip(tables,v.to_bytes(16,'big')): result^=t[b]
            return result
        for data in (h,d):
            for i in range(0,len(data),16): x=fast(x^int.from_bytes(data[i:i+16].ljust(16,bytes(1)),'big'))
        x=fast(x^((len(h)*8<<64)|(len(d)*8)))
        return (x^int.from_bytes(self.a.block(n+bytes(3)+bytes([1])),'big')).to_bytes(16,'big')
    def encrypt(self,n,d,h):
        c=self.stream(n,d); return c+self.tag(n,c,h)
    def decrypt(self,n,d,h):
        if len(d)<16 or not hmac.compare_digest(d[-16:],self.tag(n,d[:-16],h)): raise ValueError('Wrong password or damaged file')
        return self.stream(n,d[:-16])
class Scrypt:
    def __init__(self,salt,length,n,r,p): self.args=dict(salt=salt,dklen=length,n=n,r=r,p=p,maxmem=128*1024*1024)
    def derive(self,p): return hashlib.scrypt(p,**self.args)

if NativeAESGCM is not None: AESGCM=NativeAESGCM
