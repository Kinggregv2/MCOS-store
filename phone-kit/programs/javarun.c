// SPDX-License-Identifier: GPL-3.0-or-later
// Starts a Java program on a phone:   libjavarun.so JAVA_HOME [-Xmx.. -Dname=value -cp JARS] MAIN.CLASS [ARGUMENTS]
// Java itself sits in the app's own files, from where Android starts no programs but does load libraries.
#include <dlfcn.h>
#include <jni.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int count;
static char **words;

static int wrong(const char *what, const char *why) {
    fprintf(stderr, "javarun: %s: %s\n", what, why ? why : "?");
    return 1;
}

static int run(void) {
    char path[4096];
    snprintf(path, sizeof path, "%s/lib/server/libjvm.so", words[1]);
    void *jvm = dlopen(path, RTLD_NOW | RTLD_GLOBAL);
    if (!jvm) return wrong("libjvm.so", dlerror());
    jint (*create)(JavaVM **, void **, void *) = (jint (*)(JavaVM **, void **, void *)) dlsym(jvm, "JNI_CreateJavaVM");
    if (!create) return wrong("JNI_CreateJavaVM", dlerror());
    JavaVMOption *options = calloc(count, sizeof *options);
    int n = 0, i = 2;
    for (; i < count && words[i][0] == '-'; i++) {
        if (!strcmp(words[i], "-cp") && i + 1 < count) {
            char *cp = malloc(strlen(words[i + 1]) + 32);
            sprintf(cp, "-Djava.class.path=%s", words[++i]);
            options[n++].optionString = cp;
        } else options[n++].optionString = words[i];
    }
    if (i >= count) return wrong("main class", "missing");
    JavaVMInitArgs args = {JNI_VERSION_1_6, n, options, JNI_FALSE};
    JavaVM *vm;
    JNIEnv *env;
    jint r = create(&vm, (void **) &env, &args);
    if (r) { snprintf(path, sizeof path, "error %d", (int) r); return wrong("Java didn't start", path); }
    for (char *c = words[i]; *c; c++) if (*c == '.') *c = '/';
    jclass type = (*env)->FindClass(env, words[i]);
    jmethodID start = type ? (*env)->GetStaticMethodID(env, type, "main", "([Ljava/lang/String;)V") : NULL;
    if (start) {
        jobjectArray list = (*env)->NewObjectArray(env, count - i - 1, (*env)->FindClass(env, "java/lang/String"), NULL);
        for (int k = i + 1; k < count; k++) (*env)->SetObjectArrayElement(env, list, k - i - 1, (*env)->NewStringUTF(env, words[k]));
        (*env)->CallStaticVoidMethod(env, type, start, list);
    }
    int bad = (*env)->ExceptionCheck(env);
    if (bad) (*env)->ExceptionDescribe(env);
    (*vm)->DestroyJavaVM(vm);
    return bad;
}

static void *thread(void *_) {
    exit(run());
}

int main(int argc, char **argv) {
    count = argc;
    words = argv;
    if (argc < 3) return wrong("usage", "libjavarun.so JAVA_HOME [OPTIONS] MAIN.CLASS [ARGUMENTS]");
    // (Android's app processes hold back signals that Java works with)
    sigset_t none;
    sigemptyset(&none);
    sigprocmask(SIG_SETMASK, &none, NULL);
    // (Java wants more room for its first thread than a program's main one has)
    pthread_attr_t big;
    pthread_attr_init(&big);
    pthread_attr_setstacksize(&big, 8 << 20);
    pthread_t t;
    if (pthread_create(&t, &big, thread, NULL)) return wrong("thread", "not started");
    pthread_join(t, NULL);
}
