package apkrun;

import org.robolectric.annotation.Implementation;
import org.robolectric.annotation.Implements;
import org.robolectric.annotation.RealObject;
import org.xml.sax.EntityResolver;
import org.xml.sax.ErrorHandler;
import org.xml.sax.InputSource;
import org.xml.sax.SAXException;
import org.xml.sax.SAXParseException;
import org.xml.sax.XMLReader;

import java.io.IOException;
import java.io.StringReader;

/**
 * android.util.Xml.parse (SAX) runs on ExpatReader, whose parser is native code: every app that reads a feed with it was
 * "SKIP native" (billthefarmer's Currency, 2027-01-01). Same handlers and features, parsed by the JVM's own SAX parser.
 * As on a phone, a DTD or entity from outside the document is never loaded unless the app set an EntityResolver.
 */
@Implements(className = "org.apache.harmony.xml.ExpatReader", isInAndroidSdk = false)
public class SaxParser {
    private static final String F = "http://xml.org/sax/features/", LEXICAL = "http://xml.org/sax/properties/lexical-handler";
    @RealObject private XMLReader reader;

    @Implementation
    protected void parse(InputSource in) throws IOException, SAXException {
        XMLReader jvm;
        try { jvm = javax.xml.parsers.SAXParserFactory.newInstance().newSAXParser().getXMLReader(); }
        catch (javax.xml.parsers.ParserConfigurationException e) { throw new SAXException(e); }
        for (String f : new String[]{"namespaces", "namespace-prefixes"}) jvm.setFeature(F + f, reader.getFeature(F + f));
        EntityResolver own = reader.getEntityResolver();
        jvm.setEntityResolver(own != null ? own : (publicId, systemId) -> new InputSource(new StringReader("")));
        jvm.setContentHandler(reader.getContentHandler());
        jvm.setDTDHandler(reader.getDTDHandler());
        Object lexical = reader.getProperty(LEXICAL);
        if (lexical != null) jvm.setProperty(LEXICAL, lexical);
        ErrorHandler eh = reader.getErrorHandler();
        jvm.setErrorHandler(new ErrorHandler() {   // expat does not validate: it knows fatal errors only
            @Override public void warning(SAXParseException e) { }
            @Override public void error(SAXParseException e) { }
            @Override public void fatalError(SAXParseException e) throws SAXException { if (eh != null) eh.fatalError(e); throw e; }
        });
        jvm.parse(in);
    }
}
