QT += core gui quick qml network concurrent testlib quickcontrols2
CONFIG += console c++17
CONFIG -= app_bundle
TARGET = personal-ui-test
INCLUDEPATH += ../personal
SOURCES += personal-ui.cpp ../personal/personal.cpp ../personal/personalhttp.cpp
HEADERS += ../personal/personal.h ../personal/personalhttp.h
