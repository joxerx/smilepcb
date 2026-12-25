// Local negotiated routing. Board positions in mm, grid costs in centi-mm.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <iostream>
#include <queue>
#include <string>
#include <tuple>
#include <vector>
#include <numeric>
using namespace std;
using Mask=uint64_t;
using Points=vector<int>;
using Paths=vector<Points>;
struct Net {
 string label;
 int width;
 vector<Points> terminals;
 Paths paths;
};
static constexpr double pitch=.10;
static constexpr double radius[]={.085,.105,.16,.25};
static constexpr int inf=1000000000;
static double ox,oy,xmax,ymax;
static int W,H,N;
static vector<Net> nets;
static vector<int> fixedNet[4],hist[4],distances,parent,terminal,seen,closed;
static vector<Mask> occupied[4];
static int epoch=0;
static vector<pair<int,int>> disks[4][4];
int X(int i){return i%W;}
int Y(int i){return (i%N)/W;}
int Z(int i){return i/N;}
void block(int w,int a,int net){
 auto &f=fixedNet[w][a];if(!net || (f && f!=net))f=-1;else f=net;
}
void paint(int i,int group,int layer,int kind,double x,double y,double u,double v,double r){
 double reach=r+.65;
 int left=max(0,(int)floor((min(x,u)-reach-ox)/pitch)),right=min(W-1,(int)ceil((max(x,u)+reach-ox)/pitch));
 int top=max(0,(int)floor((min(y,v)-reach-oy)/pitch)),bot=min(H-1,(int)ceil((max(y,v)+reach-oy)/pitch));
 double a=u-x,b=v-y;
 for(int h=top;h<=bot;h++)for(int k=left;k<=right;k++){
    double px=ox+pitch*k,py=oy+pitch*h;
    double t=clamp(((px-x)*a+(py-y)*b)/max(1e-14,a*a+b*b),0.,1.);
    double d=hypot(px-x-t*a,py-y-t*b)-r;
    if(kind==1||kind==4||kind==6)d=hypot(max({x-px,px-u,0.}),max({y-py,py-v,0.}));
    int id=h*W+k;
    double gap=kind==3?.255:kind==4?.21:.162;
    for(int z=0;z<2;z++)if(layer&(1<<z)){
        int j=id+z*N;
        if(group && kind!=3 && d<=.00001 && (kind!=6 || hypot(px-(x+u)/2,py-(y+v)/2)<r))nets[i].terminals[group-1].push_back(j);
        for(int w=0;w<3;++w)if(d<gap+radius[w])block(w,j,i);
    }
    if(d<gap+.25)block(3,id,(kind==0||kind==1||kind==2)?i:0);
    if((kind==1||kind==2||kind==6) && d<.275)block(3,id,0);
 }
}
void visitDisk(int point,int width,int w,Mask bit,bool add){
    int z=Z(point);
    for(auto [dx,dy]:disks[width][w]){
        int x=X(point)+dx,y=Y(point)+dy;
        if(x<0 || x>=W || y<0 || y>=H)continue;
        int pos=x+y*W;
        auto mark=[&](int a){auto &m=occupied[w][a];if(add)m|=bit;else m&=~bit;};
        if(w==3)mark(pos);
        else if(width==3){mark(pos);mark(pos+N);}
        else mark(pos+z*N);
    }
}
template<class F> void each(const Points &path,int width,F op){
   for(int k=0;k<(int)path.size();k++){
       int a=path[k];
       op(a,width);
       if(k && Z(a)!=Z(path[k-1]))op(a%N,3);
   }
}
void mark(const Points &path,int i,bool add){
 each(path,nets[i].width,[&](int a,int w){
    for(int m=0;m<4;m++)visitDisk(a,w,m,Mask(1)<<i,add);
 });
}
using State=tuple<int,int,int>;
int penalty,iteration;
bool legal(int a,int w,int net){int c=fixedNet[w][a];return c==0||c==net;}
int cost(int a,int w,int net){
 Mask other=occupied[w][a]&~(Mask(1)<<net);
 return hist[w][a]+(other?penalty:0);
}
bool wire(int i){
    auto &net=nets[i];
    int w=net.width;
    vector<Points> terms=net.terminals;
    for(auto&c:terms){
        c.erase(remove_if(c.begin(),c.end(),[&](int a){return !legal(a,w,i);}),c.end());
        if(c.empty()){cerr<<"no contact "<<net.label<<endl;return false;}
    }
    sort(terms.begin(),terms.end(),[](auto&a,auto&b){return a.size()<b.size();});
    if(iteration%3==2)reverse(terms.begin(),terms.end());
    Points tree=terms.back();terms.pop_back();
    constexpr int dx[]={1,1,0,-1,-1,-1,0,1};
    constexpr int dy[]={0,1,1,1,0,-1,-1,-1};
    while(!terms.empty()){
        ++epoch;
        int xl=W,yl=H,xr=0,yr=0;
        for(int t=0;t<(int)terms.size();t++)for(int a:terms[t]){
            terminal[a]=t;xl=min(xl,X(a));xr=max(xr,X(a));yl=min(yl,Y(a));yr=max(yr,Y(a));
        }
        priority_queue<State,vector<State>,greater<State>> q;
        auto push=[&](int p,int a,int g){
            if(seen[a]==epoch && distances[a]<=g)return;
            seen[a]=epoch;distances[a]=g;parent[a]=p;
            int x=max({xl-X(a),X(a)-xr,0}),y=max({yl-Y(a),Y(a)-yr,0});
            int h=10*max(x,y)+4*min(x,y);
            q.emplace(g+h,g,a);
        };
        for(int a:tree)push(-1,a,cost(a,w,i));
        int end=-1;
        while(!q.empty()){
            auto [_,g,a]=q.top();q.pop();
            if(g!=distances[a]||closed[a]==epoch)continue;
            closed[a]=epoch;
            if(terminal[a]>=0){end=a;break;}
            int x=X(a),y=Y(a);
            for(int j=0;j<8;j++){
                if(x+dx[j]<0||x+dx[j]>=W||y+dy[j]<0||y+dy[j]>=H)continue;
                int off=dx[j]+dy[j]*W,n=a+off;
                if(!legal(n,w,i)||closed[n]==epoch)continue;
                int bend=(parent[a]>=0 && Z(parent[a])==Z(a) && a-parent[a]!=off)?23:0;
                push(a,n,g+(j%2?14:10)+bend+cost(n,w,i));
            }
            int v=a%N,n=v+(1-Z(a))*N;
            if(legal(v,3,i)&&closed[n]!=epoch&&legal(n,w,i)){
                push(a,n,g+280+cost(v,3,i)*3+cost(n,w,i));
            }
        }
        int endpoint=end<0?-1:terminal[end];
        for(auto&c:terms)for(int a:c)terminal[a]=-1;
        if(end<0){cerr<<"no path "<<net.label<<" groups "<<terms.size()<<"/"<<net.terminals.size()<<endl;return false;}
        Points path;
        for(int j=end;j>=0;j=parent[j])path.push_back(j);
        mark(path,i,true);net.paths.push_back(path);
        tree.insert(tree.end(),path.begin(),path.end());
        tree.insert(tree.end(),terms[endpoint].begin(),terms[endpoint].end());
        terms.erase(terms.begin()+endpoint);
    }
    return true;
}
void output(){
 cout.precision(10);
 for(int i=1;i<(int)nets.size();i++){
    auto &n=nets[i];
    for(auto &path:n.paths){
       cout<<n.label<<' '<<radius[n.width]*2;
       for(int k=0;k<(int)path.size();k++){
          int a=path[k];
          if(k && k+1<(int)path.size() && a-path[k-1]==path[k+1]-a)continue;
          cout<<' '<<ox+pitch*X(a)<<' '<<oy+pitch*Y(a)<<' '<<Z(a);
       }
       cout<<'\n';
    }
 }
}
int main(){
 int count;
 if(!(cin>>ox>>oy>>xmax>>ymax>>count)||count<0||count>60)return 1;
 if(!(xmax>=ox && xmax-ox<=500 && ymax>=oy && ymax-oy<=500))return 1;
 W=1+int((xmax-ox)/pitch);H=1+int((ymax-oy)/pitch);N=W*H;
 if(W<1||H<1||N>5000000)return 1;
 if(count==0)return 0;
 for(int w=0;w<4;w++){
    occupied[w].resize(2*N);fixedNet[w].resize(2*N);hist[w].resize(2*N);
    for(int a=0;a<N;a++)if(ymax-oy-Y(a)*pitch<radius[w]+.21)block(w,a,0),block(w,a+N,0);
    for(int v=0;v<4;v++)for(int a=-8;a<=8;a++)for(int b=-8;b<=8;b++){
        if(hypot(a,b)*pitch<radius[w]+radius[v]+.161)disks[w][v].emplace_back(a,b);
    }
 }
 distances.resize(2*N);parent.resize(2*N);terminal.resize(2*N,-1);closed.resize(2*N);seen.resize(2*N);
 nets.resize(count+1);
 for(int i=1;i<=count;i++){
    int k;cin>>nets[i].label>>nets[i].width>>k;
    if(!cin||k<2||k>1000||nets[i].width<0||nets[i].width>2)return 1;
    nets[i].terminals.resize(k);
 }
 int id,c,l,t;double x,y,u,v,r;
 while(cin>>id>>c>>l>>t>>x>>y>>u>>v>>r){
    if(id<0||id>count||c<0||c>(int)nets[id].terminals.size())return 1;
    paint(id,c,l,t,x,y,u,v,r);
 }
 Points order(count);iota(order.begin(),order.end(),1);
 Mask active=(Mask(1)<<(count+1))-2;
 for(iteration=0;iteration<65;iteration++){
    penalty=min(2600,30+iteration*18+iteration*iteration);
    if(iteration)rotate(order.begin(),order.begin()+1,order.end());
    for(int i:order)if(active&(Mask(1)<<i)){
        for(auto&path:nets[i].paths)mark(path,i,false);
        nets[i].paths.clear();
        if(!wire(i))return 2;
    }
    active=0;int conflicts=0;
    for(int i:order)for(auto& path:nets[i].paths)each(path,nets[i].width,[&](int a,int w){
        Mask other=occupied[w][a]&~(Mask(1)<<i);
        if(!other)return;
        active|=other|(Mask(1)<<i);conflicts++;
        hist[w][a]+=42;
    });
    if(iteration%5==0||!active){
        cerr<<"round "<<iteration<<" collisions "<<conflicts;
        for(int i:order)if(active&(Mask(1)<<i))cerr<<' '<<nets[i].label;
        cerr<<endl;
    }
    if(!active){output();return 0;}
 }
 return 3;
}
