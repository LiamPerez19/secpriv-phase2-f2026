#A file to hold the data structures used to interact with the database
#Import this when you need to work with database information
#Resource used - working with classes and object oriented programming in python: https://docs.python.org/3/tutorial/classes.html

class Patient:
    def __init__(self,
                 userID,
                 firstName,
                 middleName,
                 lastName,
                 birthday,
                 IBAIR,
                 IBOIR,
                 BADL,
                 BODL,
                 LBSAT,
                 HBSAT,
                 BAIDT,
                 authenticator,
                 authenticatorIsPwd,
                 emergencyContactName,
                 emergencyContactPhone,
                 emergencyContactRelation
                 ):

        self.userID = userID

        #Password or pin must be used. The option provided should be in hashed form.
        self.authenticator = authenticator

        #Authenticator is a password if true, a pin otherwise
        self.authenticatorIsPwd = authenticatorIsPwd
        self.firstName = firstName
        self.middleName = middleName
        self.lastName = lastName
        
        #Birthday in the form "YYYY-MM-DD"
        self.birthday = birthday

        #Initial basal insulin rate (insulin units)
        self.IBAIR = IBAIR

        #Initial bolus insulin rate (insulin units)
        self.IBOIR = IBOIR

        #Basal insulin dosage limit (insulin units)
        self.BADL = BADL

        #Bolus insulin dosage limit (insulin units)
        self.BODL = BODL

        #Low low blood sugar alert threshold (mg/dL)
        self.LBSAT = LBSAT

        #High blood sugar alert threshold (mg/dL)
        self.HBSAT = HBSAT

        #The patient's daily basal insulin dose time as a string in the 
        #format hh:mm:ss
        self.BAIDT = BAIDT

        self.emergencyContactName = emergencyContactName
        self.emergencyContactPhone = emergencyContactPhone
        self.emergencyContactRelation = emergencyContactRelation

class Caretaker:
    #Either a pin or a password must be used
    #Pin and password should be in hashed form
    def __init__(self,
                 userID,
                 authenticator,
                 authenticatorIsPwd):

        self.userID = userID

        #Password or pin must be used. The option provided should be in hashed form.
        self.authenticator = authenticator

        #Authenticator is a password if true, a pin otherwise
        self.authenticatorIsPwd = authenticatorIsPwd

class Clinician:
    #Password should be in hashed form
    def __init__(self,
                 userID,
                 userName,
                 password
                 ):
        self.userID = userID
        self.userName = userName
        self.password = password

class Log:
    def __init__(self,
                date,
                time,
                logNumber,
                logType,
                initiatingClinicianUserName,
                initiatingUserRole,
                insulinAmount=None,
                glucoseReading=None,
                safetyLimit=None,
                newLimitVal=None):
        self.date = date
        self.time = time
        self.logNumber = logNumber
        self.logType = logType
        self.insulinAmount = insulinAmount
        self.glucoseReading = glucoseReading
        self.safetyLimit = safetyLimit
        self.newLimitVal = newLimitVal
        self.initiatingUserRole = initiatingUserRole
        self.initiatingClinicianUserName = initiatingClinicianUserName


    
