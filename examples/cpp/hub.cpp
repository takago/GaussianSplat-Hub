// C++17 / libcurl. Minimal JSON-response example; no Hub SDK.
#include <curl/curl.h>
#include <cstdlib>
#include <iostream>
#include <memory>
#include <regex>
#include <stdexcept>
#include <string>
#include <filesystem>
using std::string;
static size_t append(char* data,size_t size,size_t count,void* ptr){
    auto& out=*static_cast<string*>(ptr);auto n=size*count;
    if(n>2*1024*1024-out.size())return 0;
    out.append(data,n);return n;
}
static string id(const string& s){if(!std::regex_match(s,std::regex("[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")))throw std::runtime_error("Expected UUID");return s;}
static string kind(const string& s){if(s!="scenes"&&s!="objects")throw std::runtime_error("Choose scenes/objects");return s;}
static string encode(CURL* c,const string& s){char* p=curl_easy_escape(c,s.c_str(),static_cast<int>(s.size()));if(!p)throw std::runtime_error("Cannot encode");string out(p);curl_free(p);return out;}
int main(int argc,char** argv){
    curl_global_init(CURL_GLOBAL_DEFAULT);
    try{
        auto c=std::unique_ptr<CURL,decltype(&curl_easy_cleanup)>(curl_easy_init(),curl_easy_cleanup);if(!c)throw std::runtime_error("No curl");
        const char* env=std::getenv("GS_HUB_URL");string base=env?env:"http://127.0.0.1:27750";
        const char* k=std::getenv("GS_API_KEY");if(!k||!*k||!std::regex_match(base,std::regex("https?://[a-zA-Z0-9.:-]+/?")))throw std::runtime_error("Configure origin and key");
        if(base.back()=='/')base.pop_back();
        string cmd=argc>1?argv[1]:"",path,body,out;
        auto arg=[&](int i){if(i>=argc)throw std::runtime_error("Missing argument");return string(argv[i]);};
        auto form=std::unique_ptr<curl_mime,decltype(&curl_mime_free)>(nullptr,curl_mime_free);
        curl_slist* h=nullptr;h=curl_slist_append(h,(string("Authorization: Bearer ")+k).c_str());h=curl_slist_append(h,"Accept-Encoding: identity");
        auto headers=std::unique_ptr<curl_slist,decltype(&curl_slist_free_all)>(h,curl_slist_free_all);
        if(cmd=="info"||cmd=="services"||cmd=="generators")path="/v1/"+cmd;
        else if(cmd=="list")path="/v1/"+kind(arg(2))+"?limit=20&q="+encode(c.get(),argc>3?arg(3):"");
        else if(cmd=="get")path="/v1/"+kind(arg(2))+"/"+id(arg(3));
        else if(cmd=="job")path="/v1/jobs/"+id(arg(2));
        else if(cmd=="refresh"){path="/v1/services/"+id(arg(2))+"/test";body="{}";headers.release();headers.reset(curl_slist_append(h,"Content-Type: application/json"));}
        else if(cmd=="text"){path="/v1/jobs";auto field=arg(5);if(field!="prompt"&&field!="text")throw std::runtime_error("Choose prompt/text");body="service_id="+id(arg(2))+"&model="+encode(c.get(),arg(3))+"&name="+encode(c.get(),arg(4))+"&"+field+"="+encode(c.get(),arg(6));}
        else if(cmd=="image"){
            path="/v1/jobs";auto file=arg(5);auto size=std::filesystem::file_size(file);if(size==0||size>32*1024*1024)throw std::runtime_error("Invalid image size");
            form.reset(curl_mime_init(c.get()));if(!form)throw std::runtime_error("No multipart form");
            auto field=[&](const char* n,const string& v){auto p=curl_mime_addpart(form.get());curl_mime_name(p,n);curl_mime_data(p,v.c_str(),v.size());};
            field("service_id",id(arg(2)));field("model",arg(3));field("name",arg(4));auto p=curl_mime_addpart(form.get());curl_mime_name(p,"image");if(curl_mime_filedata(p,file.c_str())!=CURLE_OK)throw std::runtime_error("Cannot open image");curl_mime_filename(p,"input.image");curl_easy_setopt(c.get(),CURLOPT_MIMEPOST,form.get());
        }else throw std::runtime_error("See examples/README.md (download with hash checking: use other examples)");
        if(!body.empty()){curl_easy_setopt(c.get(),CURLOPT_POSTFIELDS,body.c_str());curl_easy_setopt(c.get(),CURLOPT_POSTFIELDSIZE,static_cast<long>(body.size()));}
        auto url=base+path;curl_easy_setopt(c.get(),CURLOPT_URL,url.c_str());curl_easy_setopt(c.get(),CURLOPT_HTTPHEADER,headers.get());curl_easy_setopt(c.get(),CURLOPT_FOLLOWLOCATION,0L);curl_easy_setopt(c.get(),CURLOPT_PROXY,"");curl_easy_setopt(c.get(),CURLOPT_TIMEOUT,120L);curl_easy_setopt(c.get(),CURLOPT_WRITEFUNCTION,append);curl_easy_setopt(c.get(),CURLOPT_WRITEDATA,&out);
        auto status=curl_easy_perform(c.get());long code=0;curl_easy_getinfo(c.get(),CURLINFO_RESPONSE_CODE,&code);if(status!=CURLE_OK||code<200||code>=300)throw std::runtime_error("Request failed; inspect jobs before retrying a submission (HTTP "+std::to_string(code)+")");
        std::cout<<out<<'\n';
    }catch(const std::exception& e){std::cerr<<e.what()<<'\n';curl_global_cleanup();return 1;}
    curl_global_cleanup();return 0;
}
